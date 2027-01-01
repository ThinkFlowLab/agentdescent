"""The MCP server: the CLI's verbs as tools a host agent can call.

``agentdescent mcp`` serves over stdio (or, with ``--transport streamable-http``,
over HTTP for URL-only hosts). DeepSeek Harness, Claude Code, Codex and
the other hosts all speak MCP, so this one server is the whole runtime
integration; the per-host material in ``integrations/`` is only manifests and a
skill file telling the host *when* to call these.

Three things about the shape, each a consequence of how hosts behave:

**Every tool returns quickly.** A run takes minutes to hours and a tool call has
a timeout measured in seconds, so ``start`` launches a detached run
(:mod:`agentdescent.runstore`) and returns a ``run_id``; ``status`` and ``show``
read the run directory. Nothing here blocks on ``evolve()``.

**``plan`` is separate from ``start``.** A skill can *ask* the model to show the
user the spec and the price before running; two tools *make* it. ``plan``
resolves every ref and builds the policy bundle, so a bad spec fails here, not
in round one of a detached process.

**``apply`` is its own tool, and says so.** Writing the evolved artifact over
the user's real directory is the one irreversible step, so it is never a side
effect of anything else and its description tells the calling model to confirm.

The tool bodies are plain functions (:class:`Tools`) so they can be tested and
reused without the SDK; :func:`build_server` wraps them. The SDK is imported
lazily: ``pip install "agentdescent[mcp]"``; the core stays dependency-free.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import secrets
import threading
from typing import Annotated, Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, runstore
from .cli import (NESTED_ENV, NESTED_REFUSAL, apply_with_target, demo_payload,
                 doctor_report, nested_refusal, plan_payload, require_cli_on_path,
                 require_resume_host_on_path, require_resume_not_quota_exhausted,
                 require_resume_not_solved, resolve_run_id, show_payload,
                 status_payload)
from .evolvespec import (EvolveSpec, SpecError, budget_round_overshoot_warning,
                         build_call_limit, compose, estimate)

__all__ = ["ADVANCED_ENV", "DEFAULT_HTTP_HOST", "DEFAULT_HTTP_PORT", "PATH_A_TOOLS",
           "RESCAN_ALLOW_ENV", "STREAMABLE_HTTP_REQUIRES", "TRANSPORTS",
           "HttpTokenMissing", "Tools", "TOOL_DESCRIPTIONS", "advanced_from_env",
           "build_server", "http_token", "is_loopback_host",
           "rescan_allow_from_env", "serve"]

#: Comma-separated import prefixes `audit_rescan` may resolve beyond this
#: package, read from the operator's environment.
RESCAN_ALLOW_ENV = "AGENTDESCENT_RESCAN_ALLOW"


def rescan_allow_from_env(environ: Optional[Dict[str, str]] = None
                          ) -> Tuple[str, ...]:
    """The operator's rescan allowlist, or an empty one.

    An environment variable rather than a tool parameter, and the difference is
    the entire control. `audit_rescan` resolves a "module:attribute" reference
    by **importing** the module, which runs its top level; the allowlist is what
    stands between that and any importable module on the box. A tool parameter
    is filled in by the model calling the tool, so an allowlist passed that way
    is one the caller can widen for itself -- the boundary would come down to
    the tool description asking it not to. The environment is set by the person
    running the server, before any model is in the room.
    """
    raw = (environ if environ is not None else os.environ).get(RESCAN_ALLOW_ENV, "")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


#: Default MCP discovery set (#803): demo (zero-key smoke) → doctor → plan →
#: start → status/show → apply, plus cancel/resume, diagnose, and algorithm
#: discovery/spec builders. Everything else (audit_*, release, platform,
#: experience, …) stays in the package but is only registered when
#: ``advanced=True`` / ``AGENTDESCENT_MCP_ADVANCED=1``.
PATH_A_TOOLS = frozenset({
    "demo", "doctor", "plan", "start", "status", "show", "apply", "cancel",
    "resume", "diagnose", "list_algorithms", "describe_algorithm",
    "algorithm_spec",
})
ADVANCED_ENV = "AGENTDESCENT_MCP_ADVANCED"


def advanced_from_env(environ: Optional[Dict[str, str]] = None) -> bool:
    """True when the operator opted into the full MCP tool surface."""
    raw = (environ if environ is not None else os.environ).get(ADVANCED_ENV, "")
    return raw.strip().lower() not in ("", "0", "false", "no", "off")


#: Written for the calling model: what the tool is for and what to do around it.
TOOL_DESCRIPTIONS: Dict[str, str] = {
    "demo": (
        # Keep this list in lockstep with demo.OFFLINE_ALGORITHMS / --help
        # and demo.skip_reason; evoskill runs offline (#1107, #934).
        "Run the packaged zero-key offline demo and return a payload with "
        "`ok`, `run_id`, `initial_reward`, `final_reward`, `learned`, and "
        "`next`. Optional `algorithm` names a card that runs offline "
        "(archive_selection, evoskill, gepa, dgm, ace, skillopt, rrsi). "
        "evoskill defaults to the `skill_library` fixture. Optional `kind` "
        "selects the offline fixture (`text`, `skill_dir`, or `skill_library`) "
        "when algorithm is omitted (default `skill_dir`, or `text` when "
        "algorithm is a text-only card). Needs no provider key and does not "
        "write the user's files. Call this when the user wants to see "
        "AgentDescent work, has no cases or key yet, or wants to know whether "
        "a named card can run — before doctor / plan / start. This is a short "
        "synchronous smoke, not a detached start. After a run, `next` names "
        "Path A tools (`show`, `apply` with dry_run=true and `to` under an "
        "allowed write root when the demo fixture is outside the default "
        "allowlist, then "
        "`algorithm_spec`, or `list_algorithms` then `algorithm_spec` when no "
        "card was named), not CLI verbs. A card that cannot run offline "
        "returns `ok: false` and names `algorithm_spec` rather than a CLI "
        "run recipe."),
    "doctor": (
        "Check what this machine can run: which worker agent CLIs (claude, codex, dsh, "
        "opencode) "
        "are on PATH, which provider keys are set, whether a container engine and the "
        "git ledger are available, host skill/MCP install state, and which AgentDescent "
        "version and Python interpreter this server runs. Optional `home` is the "
        "probe directory for host skill and MCP install state. Call this FIRST, "
        "before planning a run, and tell the user what is missing instead of starting a "
        "run that fails on round one."),
    "list_algorithms": (
        "List Algorithm *cards* a spec can ask for (`algorithm` field): name, summary, "
        "kinds, fidelity, and surface=card. Each card's `run` names `algorithm_spec` "
        "with the path, cases, and model and base_url (never guess those), not a CLI "
        "`algorithms run` recipe. Pass `kind` to filter to cards that run on "
        "that host artifact (text/skill_dir/…). Same-name examples/<algo>/ research "
        "ports are NOT listed — they are source-only and may differ in fidelity. Call "
        "when the user names a method or asks what exists; if they named none, the "
        "default recipe for the kind is usually right. Do not invent a name."),
    "rsi": (
        "The archive's longitudinal self-improvement trend: per decision slot, "
        "the first and best adopted reward, the gain, the adoption that set the "
        "best, and how many adoptions have happened since. Use it when the user "
        "asks whether the system is still getting better or has plateaued; it is "
        "read-only and costs no model calls. `archive` is the consolidation "
        "archive, not a run store."),
    "describe_algorithm": (
        "One Algorithm card: summary, kinds, fidelity, surface=card, source, extra "
        "cost, params, `run` (call `algorithm_spec` with the name, path, cases, "
        "and model and base_url; never guess those), and — when a same-name examples/<name>/ "
        "research port exists — research_port + fidelity_note so you do not claim "
        "paper fidelity for a mechanism slice. Call before setting "
        "`algorithm: {name, params}` or calling algorithm_spec. An "
        "unknown name's `error` names "
        "`list_algorithms`, not `agentdescent algorithms list`."),
    "algorithm_spec": (
        "Build and plan a starter spec for one named algorithm on the user's target. "
        "Pass the algorithm `name` (from list_algorithms), the absolute target `path`, and the "
        "absolute `cases` JSONL; `params` is the algorithm's params as an object "
        "(check describe_algorithm first), and `rounds`/`workers` = 1/1 is a quick "
        "trial. It writes the spec file under the operator's write allowlist "
        "(`$AGENTDESCENT_HOME` when that home is allowed, otherwise another "
        "allowed root; `agentdescent.<name>.spec.json`) unless `out` names "
        "another path under one of those roots -- never inside "
        "a directory target -- and returns the plan estimate plus `spec`, the dict "
        "to pass to start after a probed plan and a yes. It starts nothing and "
        "does not probe or set a per-call cap: after it returns, call "
        "`plan(spec, probe=true)`; if the probe refuses, "
        "give the user `next` and do not start (`ok: false`, `ready: false`). "
        "If planning the written spec fails because `model` / `base_url` "
        "are still placeholders, `warnings`, `error`, and `next` name "
        "re-calling `algorithm_spec` with `model` and `base_url` (never "
        "guess those), not CLI `--model` / `--base-url` or `init`, and do "
        "not start. If planning the written spec fails for another reason, "
        "`next` names a fix of that spec and then `plan(spec, probe=true)`, "
        "not a CLI `plan` command. "
        "An unknown name or a kind mismatch `error` names `list_algorithms` "
        "(with `kind` when the kind is known) and, when a one-file text "
        "retry applies, `algorithm_spec` with `kind=text`, `path`, `cases`, "
        "and `model` and `base_url` (never guess those), not CLI "
        "`algorithms list` / `algorithms run` / `init` / `demo --kind`. "
        "Show the estimate, get a yes, then `start` with `max_calls` (and "
        "`max_usd` beside `usd_per_call` when a price is known), starting at "
        "the plan's `agent_calls_upper_bound` (or smaller for a trial). "
        "`model`/`base_url` come from the user, never guess them."),
    "plan": (
        "Validate an EvolveSpec and estimate its cost WITHOUT running anything. Resolves "
        "every agent/scorer/policy reference and loads the data, so a wrong field fails "
        "here with its name. Returns the composed evolve() arguments, the task count, an "
        "upper bound on agent calls per round and in total, and notes. Pass budget_usd "
        "with usd_per_call to hear when the seed+one-round bound already exceeds the "
        "budget (budget is only checked between rounds). When the spec has an "
        "`algorithm`, the resolved name/params are echoed. Pass probe=true to send "
        "one minimal call per model-backed agent (the same preflight as "
        "`plan(spec, probe=true)`); a refusal returns `probe`, and prints the same refusal "
        "contract as the CLI (`ok: false`, `ready: false`) with `next` naming the "
        "fix in tool language (`doctor`, `plan(..., probe=true)`), not a CLI "
        "`plan --probe` or `agentdescent doctor`, so do not call start then. A missing-CLI "
        "or similar refusal's `error` names `doctor`, not "
        "`agentdescent doctor`. "
        "Pass max_calls (and/or max_usd with "
        "usd_per_call) to cap the run at the model call; the reply's `call_limit` is "
        "what start would enforce. A successful call without probe returns "
        "`next` naming `plan(spec, probe=true)` and then `start` with "
        "`max_calls` from the estimate (or `<N>` if none). A successful "
        "call with probe=true returns `next` naming only that capped "
        "`start` after a successful probe. Show the user the "
        "spec and the estimate and get a yes before calling start."),
    "start": (
        "Start an evolution run in the background and return its run_id at once. The run "
        "is a detached process; poll `status` about once per round (not more often) and "
        "read `show` when it is done. Never call start without having shown the user the "
        "plan. A refusal's `error` names `doctor`, not "
        "`agentdescent doctor`. A run costs real agent calls: rounds x n_workers x tasks. Pass max_calls "
        "(and/or max_usd with usd_per_call) to stop it at that many model calls; a bad "
        "value refuses before any run exists, and an operator ceiling lowers the number "
        "rather than raising it. When the spec has "
        "an `audit` block, `status` reports `audit_store` once records exist -- pass that "
        "path to audit_status to find out how far the run's scorer is from the truth."),
    "status": (
        "Progress of one run (round, best held-out reward, calls, dollars if priced, "
        "state, the last few rounds, and `audit_store` when the run has one) or, with no "
        "run_id, {store, runs} where `runs` is "
        "every run newest first and is empty when there are none. `run_id` may be "
        "`latest` or `last` for the newest run (same as the CLI). Cheap; safe to poll. "
        "Summarise round-to-round deltas for the user rather than pasting JSON."),
    "show": (
        "The evolved artifact when a run is done: for a directory, the list of files, a "
        "unified diff against the original, and the plan `apply` would execute (files "
        "written, extra files, backups); for text, the evolved instruction. Also the "
        "outcomes() histogram that says why proposals were committed or refused. Pass the "
        "run_id from start, or `latest`/`last` for the newest run (same as the CLI). "
        "Explain what changed and why; do not paste the whole tree. `apply_plan` and refusals name Path A fields (`to`, `from`, `install_to`), not CLI flags such as `--to FILE`."),
    "diagnose": (
        "Explain why a run ended where it did: solved, seed-already-solved, "
        "partial-improvement, running, "
        "cancelled, run-failed, reflector-error, scoring-mismatch, agent-failures, "
        "gate-rejected, no-improvement or unknown, with bounded evidence and the next "
        "step. `run_id` may be `latest` or `last` for the newest run (same as the CLI). "
        "Call this after `show` when the run learned little, instead of guessing "
        "from the outcome histogram. "
        "`recommendations` name Path A tools (show, apply with dry_run=true, "
        "or apply with dry_run=true and `to` under an allowed write root "
        "when the run's target is outside the write allowlist, "
        "resume, status, doctor, plan, diagnose), not CLI verbs such as "
        "`agentdescent show` or `watch`; a still-running run is followed with "
        "status, then diagnose when it ends."),
    "apply": (
        "DESTRUCTIVE: write an evolved artifact back over a target. Pass `run_id` to "
        "install a finished run's result (`latest`/`last` = newest run, same as the CLI; optional `to` / `install_to` overrides the run's target; `install_to` accepts a directory path or a host name/alias: `claude-code`, `codex`, `opencode`, `dsh`, `grok-bot`), OR "
        "pass `from` + `to`/`install_to` to install an on-disk artifact such as a campaign "
        "`final_target` -- same rules as apply with `from` (`from` requires `to` or `install_to`; mutually "
        "exclusive with `run_id`; symlinks refused; `grok-bot` never writes and returns manual save paths). Backs the original up first unless "
        "backup=false. Ask the user explicitly before calling this; use dry_run=true to "
        "preview. Returns written / unchanged / backup; `noop: true` means the target "
        "already matched, so nothing was written and no backup exists -- tell the user "
        "nothing changed. Otherwise tell them the backup path afterwards. "
        "Refusals name Path A fields (`to`, `from`, `install_to`), not CLI "
        "flags; a grok-bot refusal tells the host to call apply with `to` "
        "(not `agentdescent apply --to`) and then ask Grok Bot to save the "
        "listed files."),
    "cancel": (
        "Stop a running evolution and every worker agent it started. `run_id` may be "
        "`latest` or `last` for the newest run (same as the CLI). The run keeps its "
        "ledger and can be resumed."),
    "resume": (
        "Continue a stopped, failed or cancelled run on its existing ledger (the engine "
        "picks up where it left off). `run_id` may be `latest` or `last` for the newest "
        "run (same as the CLI). Refuses, with the provider's reset time when it named "
        "one, a run whose last failure was a spent quota (`QuotaExhausted`): wait for "
        "that reset, or pass `force=true` to retry now, not `--force`. A "
        "missing-host refusal names `doctor`, not `agentdescent doctor`. "
        "A call cap the caller gave the run (`start(max_calls=N)`) is kept as a total "
        "over all its launches: once spent, the resumed run stops before its first "
        "call and says so; pass `max_calls=M` to continue with a new total cap of M "
        "(#1375). "
        "Returns the new status."),
    "audit_status": (
        "Read a sparse-audit JSONL: how biased the run's cheap verifier is against ground "
        "truth (`delta_hat`), how *scattered* that error is (`resid_sd` -- the number the "
        "acceptance gate's uncertainty is mostly made of), how many labels it rests on, "
        "and how many units are still waiting on an oracle. Call this before quoting any "
        "reward number from a run whose reward was an agent judging an output: it is the "
        "only thing that can tell the user the loop was optimising a proxy. If "
        "`is_stale` is true the correction must not be applied and `stale_reason` says "
        "why."),
    "audit_pending": (
        "List the audited units still waiting on ground truth -- record_id, task, the "
        "output that was produced -- so a person or an experiment system can go and "
        "measure them and hand the results back through audit_resolve. Outputs are "
        "truncated; raise `limit` deliberately, a full queue is large. "
        "order='priority' puts the units the run's own merge path ranked as "
        "riskiest first -- use it when the oracle is a person or an experiment "
        "and only part of the queue will get done."),
    "audit_resolve": (
        "Attach one ground-truth score to one pending audit record. REFUSES to overwrite "
        "a record that already has a result: a second score for the same unit is either "
        "a duplicate submission or a correction, and only the user can say which -- ask "
        "them rather than retrying. Does not recompute the correction; call "
        "audit_recompute when a batch is in."),
    "audit_recompute": (
        "Re-read the audit store and re-estimate the correction. Call after resolving a "
        "batch, or when audit_status says the rectification is stale because the verifier "
        "changed."),
    "audit_scorecard": (
        "Grade a verifier before it replaces another one. Reports `sigma` first (the "
        "spread of the verifier's error) and `blockers`, which is the verdict. Do NOT "
        "recommend a verifier change on `delta_hat` falling: a mean error goes to zero "
        "when errors cancel, and on real data a correct-looking rule cut it 74% while "
        "making the verifier worse. If `ship` is false, relay the blockers verbatim."),
    "audit_rescan": (
        "Re-score the outputs the audit kept with a different verifier, and report how "
        "much of the run's recorded history it would have scored differently -- including "
        "how many artifact pairs reverse order. `verifier` is a 'module:attribute' "
        "reference; resolving it RUNS the module, so only the agentdescent package and "
        "whatever prefixes the operator set in AGENTDESCENT_RESCAN_ALLOW can be named. "
        "That list is not something this tool can widen: if the reference you need is "
        "refused, tell the user which prefix to add and why."),
    "tenant": (
        "Run one platform cycle under a workspace registry's roles, quota and "
        "audit. Pass a tenant spec object containing a nested `platform` spec "
        "plus tenant/workspace/principal/roles/quota and the tokens/cost to "
        "reserve. dry_run validates the platform refs and checks run:write "
        "without creating the DB; the run reserves quota, executes the cycle and "
        "commits usage. Refs use AGENTDESCENT_SURFACE_ALLOW; written paths use "
        "AGENTDESCENT_SURFACE_WRITE_DIRS. Roles are spec-asserted, not "
        "authenticated; the registry/quota are per-invocation and the audit "
        "trail is not persisted."),
    "meta_campaign": (
        "Run continuous meta-learning as a bounded campaign: repeated "
        "continuous_meta_run sessions over one ConsolidationStore, each in a fresh "
        "ledger repo, with RSIController target/cost/patience/session stops. Pass a "
        "meta-campaign spec object; dry_run validates refs and configs without "
        "calling builders or creating the archive. Refs use "
        "AGENTDESCENT_SURFACE_ALLOW; archive/repo_dir/out writes use "
        "AGENTDESCENT_SURFACE_WRITE_DIRS. When repo_dir is omitted the server "
        "uses a system temporary directory outside that allowlist; pass repo_dir "
        "to keep every ledger confined. A rejected rule is a normal measured "
        "session; an errored session stops the campaign with complete=false."),
    "governed_harness": (
        "Gate and sign one harness/code self-modification: safety (AST/capability "
        "gate), proof invariants, human approval, canary/rollback plan and the "
        "fail-closed promotion decision. Pass a governed-harness spec object; "
        "dry_run validates refs and scores without running the gates. Refs are "
        "gated by AGENTDESCENT_SURFACE_ALLOW; writes by "
        "AGENTDESCENT_SURFACE_WRITE_DIRS. A pending/rejected approval or failed "
        "proof never reaches promotion; only an accepted change is `promoted`."),
    "platform": (
        "Plan or run a durable five-layer RSI campaign (loop, compute, promotion, "
        "capability foundry, experience). Pass a platform spec object; dry_run=true "
        "resolves every `module:attribute` ref and validates the configs without "
        "running, dry_run=false runs the bounded campaign and returns the per-cycle "
        "report. Refs are refused unless the server operator allowlists their "
        "module prefix in AGENTDESCENT_SURFACE_ALLOW (empty refuses every ref); "
        "writes are confined to AGENTDESCENT_SURFACE_WRITE_DIRS. Optional `out` "
        "writes the JSON report atomically."),
    "platform_status": (
        "Read-only: inspect a platform campaign's SQLite run database after the "
        "process that wrote it is gone. With no `run_id`, list the most recent "
        "`limit` runs with status, best reward, generation count, accepted count "
        "and stop reason; with `run_id`, return that run's full loop report. A "
        "missing database or unknown run is an error; nothing is written."),
    "capability": (
        "Plan or run the failure-to-capability loop (traces -> task pipeline -> "
        "tool synthesis -> capability foundry -> QD archive). Pass a capability spec "
        "object; dry_run=true validates refs and loads traces, dry_run=false runs "
        "the loop and returns the pipeline/scout/archive verdict. Refs are "
        "refused unless the operator allowlists their module prefix in "
        "AGENTDESCENT_SURFACE_ALLOW (empty refuses every ref); writes are "
        "confined to AGENTDESCENT_SURFACE_WRITE_DIRS."),
    "ops": (
        "Plan or publish terminal runs from a SQLite run database into the "
        "control room: console, lineage, telemetry, RSI metrics and alerts. dry_run "
        "counts the runs first. `out` writes the JSON report; `prometheus` writes "
        "Prometheus text. A tenant/workspace with no terminal runs is a no-op, not "
        "an error. `out`/`prometheus` must be under "
        "AGENTDESCENT_SURFACE_WRITE_DIRS."),
    "experience_cycle": (
        "Run one guarded adaptive experience cycle: ingest new records, choose "
        "validation/anchors through the preference/recall/history cascade, and "
        "delegate the update and forgetting guard to ExperienceEngine. Supply "
        "action names and the feature dimension; `records`/`validation`/`anchors` "
        "are lists or JSONL paths. `store` must be under "
        "AGENTDESCENT_SURFACE_WRITE_DIRS. Returns the plan, ingested ids and the "
        "update decision (accepted/rolled_back/reason)."),
    "experience_report": (
        "Summarise an ExperienceStore JSONL: rows, accepted count, action "
        "histogram, mean action reward, last run id and feature dimensions. A "
        "missing store reports zero rows; it does not create the file."),
    "experience_ingest": (
        "Append ExperienceRecord objects (list or JSONL path) to an experience "
        "store, deduplicating by run_id. Returns the new ids, how many already "
        "existed, and the updated summary. `store` must be under "
        "AGENTDESCENT_SURFACE_WRITE_DIRS."),
    "experience_recall": (
        "Nearest stored ExperienceRecords to a feature vector. `features` is a list "
        "or comma-separated string; records with a different feature dimension are "
        "skipped. Returns distance plus the full record."),
    "experience_update": (
        "Run the guarded continual-meta update over validation rows with anchors, "
        "using the same ExperienceEngine forgetting guard as the library. Supply "
        "action names and the feature dimension; returns the update decision, "
        "before/after/drift and whether it rolled back."),
    "experience_replay": (
        "Fit a Bradley-Terry preference model from pairwise preferences, rank a "
        "source experience store, and replay the preferred slice into a separate "
        "engine store. Source and store must be different files. Returns the "
        "selected/ingested ids and the fitted-model replay report."),
    "release": (
        "Gate and sign one release from paired task scores: build the same trusted "
        "evidence as `evolve`, run the fail-closed promotion decision, and only on "
        "an accepted promotion write a signed `ArtifactManifest` and lineage node. "
        "`before` and `after` are task -> score objects for the same held-out tasks; "
        "`artifact_hash` is required and is the manifest identity. The signing "
        "secret is read from `secret_env` (default AGENTDESCENT_RELEASE_KEY) or "
        "`secret_file`, never from a tool argument. A reject/defer is a normal "
        "result with `released: false`; ask the user before treating any release as "
        "final. Pass `lineage` to persist and extend the receipt graph."),
    "release_verify": (
        "Read-only: verify a signed release receipt written by the `release` "
        "tool. Recomputes the HMAC over the embedded manifest, so an "
        "edited artifact hash, evidence or signature fails; `valid: false` is a "
        "normal result with a reason, not an error. Pass `key_id` to pin the "
        "expected signer, and `lineage` to require the artifact node to carry the "
        "same manifest hash. The signing secret is read only from the server's "
        "`AGENTDESCENT_RELEASE_KEY`; the tool has no secret argument."),
    "safety": (
        "Read-only: is a consolidation archive (the rules meta runs adopted) safe to "
        "keep seeding new runs from? Returns `verdict` (safe / caution / unsafe), a "
        "one-line `reason`, counts of rules, unexamined, flagged and demoted ones, and "
        "every `check` with its status. Pass `audit` (a MetaAuditStore JSONL) to check "
        "verifier bias -- without it that check is a warning, not a pass. `archive` "
        "defaults to $AGENTDESCENT_HOME/archive; a missing one is an error and is never "
        "created. Relay the verdict and every non-ok check before the user seeds "
        "from the archive."),
    "portfolio": (
        "Read-only: rank a consolidation archive's layers by return per cost and "
        "propose how to split the next budget window between them (`reallocated`, "
        "with a `reasons` line per layer). Only reports the suggestion; nothing is "
        "written or applied. `archive` defaults to $AGENTDESCENT_HOME/archive; a missing "
        "or empty one is an error."),
    "audit_trace": (
        "Read-only: trace one archived adoption (`run_id`) through its evidence rings "
        "-- archive record, meta-gain audit, inner-reward audit -- and say whether the "
        "chain is `verified`, with each link's status and reason. Pass `meta_audit` / "
        "`inner_audit` store paths for those rings; a ring with no store is reported as "
        "missing evidence, not as passing. The CLI `audit --harness` ring needs a "
        "module reference and is not available on this tool."),
    "audit_drift": (
        "Chart the correction across verifier versions with an EWMA control chart. A "
        "`bias-up` signal means the loop is finding answers the verifier likes and the "
        "truth does not. A `signal-lost` signal means the verifier no longer predicts the "
        "truth -- the fix is a different verifier, not more labels. If `overlapping` is "
        "true the limits do not apply and an alarm is not evidence; say so."),
    "traces_digest": (
        "Read-only: summarise raw agent trajectories (a JSONL/JSON array of run_id, "
        "task_id, step, kind, name, text/payload events) into a layered evidence digest: "
        "per-run and per-task counts, normalised failure signatures, and a token-bounded "
        "`text` block a reflector can consume. Every signature carries the source event "
        "ids. Pass `signature` (or `run_id`/`task_id`) to drill back into the raw events "
        "instead. The output is deterministic and no model or network call is made; "
        "the server reads any trace path it is given, like the other read-only path "
        "tools."),
}


def _first_run_next(payload: Dict[str, Any], *, lead: str = "",
                    already_probed: bool = False) -> str:
    """The host-facing first-run ``next``: probe, then a capped ``start`` (#1296).

    MCP tools speak tool names, not CLI verbs. The bound is the plan's own
    ``estimate.agent_calls_upper_bound``; ``<N>`` is the placeholder when
    that number is not known yet (the same convention as the CLI ``<N>``).

    #1303: when this invocation already probed, ``next`` is the capped
    ``start`` only, matching how the CLI ``plan --probe`` drops the
    preflight after a successful probe (#1217).
    """
    calls = (payload.get("estimate") or {}).get("agent_calls_upper_bound")
    cap = (str(int(calls)) if isinstance(calls, (int, float))
           and not isinstance(calls, bool) and calls > 0 else "<N>")
    start = f"call start with `spec` and max_calls={cap}"
    if already_probed:
        return f"{lead}{start}"
    body = (f"call plan with `spec` and probe=true; if that refuses, follow "
            f"its next and do not start; otherwise {start}")
    return f"{lead}{body}"


def _failed_plan_next() -> str:
    """Host-facing ``next`` when ``algorithm_spec`` wrote a spec that plan refused (#1305).

    The CLI retry is ``agentdescent plan <path> --probe``. Hosts should
    call the ``plan`` tool, not a CLI verb, and must not start.
    """
    return (
        "fix the written spec, then call plan with that spec and "
        "probe=true; if that refuses, follow its next and do not start"
    )


def _placeholder_refusal_next() -> str:
    """Host-facing ``next`` when ``algorithm_spec`` left model/URL placeholders (#1319).

    The CLI warning says ``re-run with `--model` / `--base-url``` and the
    failed-plan retry is to edit the spec and ``plan --probe``. Hosts should
    re-call this tool with ``model`` and ``base_url`` (never guess those)
    and must not start.
    """
    return (
        "re-call algorithm_spec with `model` and `base_url` (never guess those) "
        "and do not start"
    )


def _data_repair_next(data_step: str, *, placeholder: bool = False) -> str:
    """Host-facing ``next`` when ``algorithm_spec``'s plan refused the cases file (#1382).

    The written spec is fine; the cases file needs rows or needs to exist.
    With unfilled placeholders too, hosts re-call this tool with ``model``
    and ``base_url`` instead of planning.
    """
    if placeholder:
        return (f"{data_step}, then re-call algorithm_spec with `model` and "
                "`base_url` (never guess those) and do not start")
    return (f"{data_step}, then call plan with the written spec and "
            "probe=true; if that refuses, follow its next and do not start")


def _is_placeholder_refusal(result: Dict[str, Any]) -> bool:
    """True when the ``algorithm_spec`` failure is still-unfilled placeholders (#1319)."""
    err = result.get("error")
    return isinstance(err, str) and "is still the placeholder" in err


def _path_outside_write_dirs(path: Optional[str],
                             write_dirs: Optional[Sequence[str]]) -> bool:
    """True when ``path`` is set and not under any allowed write root (#1339).

    Used so MCP ``demo`` / ``diagnose`` do not recommend a bare ``apply``
    that the default allowlist will refuse. An empty allowlist refuses
    every path. A missing path is not classified as outside, so a
    diagnose report with no target keeps today's wording.
    """
    if not path or not isinstance(path, str) or not path.strip():
        return False
    from .surface_common import SurfaceError, ensure_write_path

    try:
        ensure_write_path(path, name="to", allow=tuple(write_dirs or ()))
    except SurfaceError:
        return True
    return False


def _mcp_apply_preview_next(*, needs_to: bool) -> str:
    """Host-facing ``apply`` preview step; require ``to`` when refused (#1339)."""
    if needs_to:
        return (
            "call apply with this run_id, dry_run=true, and "
            "to=<a path under an allowed write root> to preview the write"
        )
    return "call apply with this run_id and dry_run=true to preview the write"


def _mcp_demo_next(payload: Dict[str, Any],
                   *,
                   write_dirs: Optional[Sequence[str]] = None) -> List[str]:
    """Host-facing ``next`` after MCP ``demo`` finishes a run (#1307, #1339).

    ``demo_payload`` is shared with the CLI, so its ``next`` names
    ``agentdescent show`` / ``algorithms run`` / ``init`` / ``plan --probe``
    / ``evolve``. Hosts should call Path A tools, not a CLI they may not
    have. ``algorithm_spec`` already returns the probed, capped first-run
    ``next``, so this list stops there and tells the host to follow it.
    When the demo fixture is outside the operator's write allowlist, the
    apply step also names ``to`` under an allowed root, so the host is
    not sent to a call the default confinement will refuse. The CLI
    ``demo`` / ``demo --json`` next is unchanged.
    """
    inspect = [
        "call show with this run_id",
        _mcp_apply_preview_next(
            needs_to=_path_outside_write_dirs(
                payload.get("dir") if isinstance(payload.get("dir"), str)
                else None,
                write_dirs)),
    ]
    if payload.get("algorithm"):
        own = (
            "to run this card on the user's data, call algorithm_spec with "
            "the name, their path and cases, and model and base_url (never "
            "guess those), plus rounds=1 and workers=1; if that refuses, "
            "follow its next and do not start; otherwise follow its next"
        )
    else:
        own = (
            "to run on the user's data, call list_algorithms and then "
            "algorithm_spec with the card they pick, their path and cases, "
            "and model and base_url (never guess those), plus rounds=1 and "
            "workers=1; if that refuses, follow its next and do not start; "
            "otherwise follow its next"
        )
    return [*inspect, own]


def _mcp_run_recipe(text: str) -> str:
    """Rewrite the shared CLI ``run`` recipe into Path A tool language (#1313).

    ``Algorithm.describe()`` is shared with the CLI, so ``run`` is
    ``agentdescent algorithms run NAME TARGET CASES --model <model>
    [--base-url <url>]``. Hosts should call ``algorithm_spec``, not a
    CLI they may not have. The CLI ``algorithms show`` / list recipe
    is unchanged. No model name is guessed.
    """
    prefix = "agentdescent algorithms run "
    suffix = " <your-cases.jsonl> --model <model> [--base-url <url>]"
    if not text.startswith(prefix):
        return text
    rest = text[len(prefix):]
    if rest.endswith(suffix):
        head = rest[:-len(suffix)]
        name, sep, target = head.partition(" ")
        if sep and name and target:
            return (
                f"call algorithm_spec with name={name}, path={target}, "
                f"cases=<your-cases.jsonl>, and model and base_url "
                f"(never guess those)"
            )
    return (
        "call algorithm_spec with the name, their path and cases, "
        "and model and base_url (never guess those)"
    )


def _mcp_algorithm_card(card: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a card and rewrite its ``run`` field for MCP hosts (#1313)."""
    out = dict(card)
    run = out.get("run")
    if isinstance(run, str):
        out["run"] = _mcp_run_recipe(run)
    return out


def _mcp_cards_note(note: str) -> str:
    """Rewrite the shared list note's CLI ``--kind`` into the Path A field (#1321)."""
    return note.replace("Filter with --kind / kind=", "Filter with `kind`")


def _mcp_demo_error(message: str) -> str:
    """Rewrite a demo CLI refusal into tool language (#1307, #1323).

    The shared ``demo_payload`` error tells the operator to run
    ``agentdescent algorithms run … --model / --base-url``, or names
    ``demo --kind`` / ``demo --algorithm`` / ``agentdescent algorithms
    list``. Hosts should call ``algorithm_spec``, pass ``kind`` /
    ``algorithm``, or call ``list_algorithms``, not a CLI they may not
    have. The live-model sentence is rewritten first; remaining kind
    and name refusals go through ``_mcp_gate_wording``. No model name
    is guessed. The CLI ``demo`` wording is unchanged.
    """
    marker = "Run it for real with `agentdescent algorithms run "
    idx = message.find(marker)
    if idx >= 0:
        message = (
            message[:idx]
            + "Run it for real by calling algorithm_spec with the name, "
              "their path and cases, and model and base_url (never guess "
              "those). Call describe_algorithm first for its parameters"
        )
    rewritten = (
        message
        .replace("demo --kind must be", "kind must be")
        .replace("demo --kind skill_library does not",
                 "demo with kind=skill_library does not")
        .replace("demo --kind skill_dir does not",
                 "demo with kind=skill_dir does not")
        .replace("demo --kind text:", "demo with kind=text:")
        .replace("demo --algorithm:", "demo:")
        .replace("or omit --algorithm", "or omit `algorithm`")
    )
    return _mcp_gate_wording(rewritten)


def _mcp_probe_failed_next(text: str) -> str:
    """Rewrite a shared probe-repair sentence into tool language (#1309).

    ``first_failed_next`` is shared with the CLI, so a ProviderConfigError
    says ``re-run plan --probe`` and a generic refusal says
    ``run `agentdescent doctor`, then re-run plan --probe``. Hosts should
    call ``doctor`` and ``plan(..., probe=true)``, not CLI verbs. Already
    tool-neutral repairs (subscription / quota) are left alone. The CLI
    ``plan --probe`` next is unchanged.
    """
    rewritten = text.replace(
        "run `agentdescent doctor`, then re-run plan --probe",
        "call doctor, then call plan with `spec` and probe=true",
    )
    return rewritten.replace(
        "re-run plan --probe",
        "call plan with `spec` and probe=true",
    )


def _mcp_diagnose_recommendations(
        recs: List[Any], run_id: str, *,
        target: Optional[str] = None,
        write_dirs: Optional[Sequence[str]] = None) -> List[str]:
    """Rewrite shared diagnose recommendations into Path A tool language (#1311, #1339).

    ``diagnose_payload`` is shared with the CLI, so its recommendations name
    ``agentdescent show`` / ``apply --dry-run`` / ``resume`` / ``watch`` /
    ``diagnose`` / ``doctor``. Hosts should call Path A tools, not a CLI they
    may not have. There is no ``watch`` tool; a still-running run is followed
    with ``status``, then ``diagnose`` when it ends. When the run's target
    is outside the write allowlist, the apply recommendation also names
    ``to`` under an allowed root. The CLI ``diagnose`` / ``diagnose --json``
    recommendations are unchanged.
    """
    needs_to = _path_outside_write_dirs(target, write_dirs)
    return [_mcp_diagnose_recommendation(str(item), run_id, needs_to=needs_to)
            for item in recs]


def _mcp_diagnose_recommendation(text: str, run_id: str, *,
                                 needs_to: bool = False) -> str:
    """Rewrite one shared diagnose recommendation into tool language (#1311, #1339)."""
    rewritten = text
    apply_rewrite = (
        "call apply with this run_id, dry_run=true, and "
        "to=<a path under an allowed write root>, then call apply "
        "without dry_run with the same to"
        if needs_to else
        "call apply with this run_id and dry_run=true, then call apply "
        "without dry_run"
    )
    # More specific CLI phrases first so a shorter token cannot eat them.
    replacements = (
        (f"`agentdescent apply {run_id} --dry-run`, then rerun it without --dry-run",
         apply_rewrite),
        (f"inspect the remaining failures in `agentdescent show {run_id} --json`",
         "call show with this run_id and inspect the remaining failures"),
        (f"read status.json (`agentdescent show {run_id}`) for the first failure",
         "call show with this run_id for the first failure"),
        (f"`agentdescent show {run_id}`",
         "call show with this run_id"),
        (f"follow it with `agentdescent watch {run_id}`, then "
         f"`agentdescent diagnose {run_id}` when it ends",
         "poll it with status, then call diagnose when it ends"),
        (f"`agentdescent resume {run_id} --max-calls <N>`",
         "call resume with this run_id and max_calls=<N>"),
        ("`agentdescent evolve <spec>`",
         "`start` with the spec"),
        (f"`agentdescent resume {run_id}`",
         "call resume with this run_id"),
        ("run `agentdescent doctor` before retrying",
         "call doctor before retrying"),
        ("(`agentdescent doctor`)",
         "(call doctor)"),
        ("run `show --json` and read samples/rejected",
         "call show with this run_id and read samples/rejected"),
        ("re-run `plan` with the same data",
         "call plan with the same spec"),
    )
    for old, new in replacements:
        rewritten = rewritten.replace(old, new)
    return rewritten


def _mcp_empty_store_wording(text: str) -> str:
    """Rewrite the shared empty-store latest/last CLI hint into Path A tools (#1327).

    ``resolve_run_id`` is shared with the CLI, so an empty store says
    ``start one with `agentdescent demo` or `agentdescent evolve```.
    Hosts should call ``demo`` or ``start``, not a CLI they may not have.
    The CLI wording is unchanged.
    """
    return text.replace(
        "start one with `agentdescent demo` or `agentdescent evolve`",
        "call `demo` or call `start` with a spec",
    )


def _mcp_apply_wording(text: str) -> str:
    """Rewrite shared apply/show CLI flags into Path A field names (#1315).

    ``apply_payload`` / ``show_payload`` / ``_grok_bot_apply_message`` are
    shared with the CLI, so refusals name ``--to FILE``, ``--from``,
    ``--install-to``, ``--home``, and ``agentdescent apply … --to …``.
    Hosts should use the Path A fields ``to`` / ``from`` / ``install_to``
    / ``home`` and the ``apply`` / ``show`` tools, not a CLI they may not
    have. The CLI ``apply`` / ``show`` wording is unchanged.
    """
    text = _mcp_empty_store_wording(text)
    if text == "--to PATH":
        return "to"

    def _cli_apply(match: re.Match[str]) -> str:
        dest = match.group(2)
        return (
            f"call apply with this run_id and to={dest} "
            "(do not pass install_to=grok-bot)"
        )

    rewritten = text.replace(
        "materialize with `agentdescent apply <run_id> --to <dir>`",
        "materialize by calling apply with the run_id and to=<dir> "
        "(do not pass install_to=grok-bot)",
    )
    rewritten = re.sub(
        r"`agentdescent apply ([^` ]+) --to ([^`]+)`",
        _cli_apply,
        rewritten,
    )
    replacements = (
        ("pass --to FILE to write it to a file, or read it with `show`",
         "pass to set to a file, or read it with show"),
        ("pass --to PATH to write the rule, or read it with `show`",
         "pass to set to a path to write the rule, or read it with show"),
        ("pass --to FILE to write it to a file",
         "pass to set to a file"),
        ("pick another --to",
         "pick another to path"),
        ("--to/--install-to",
         "to/install_to"),
        ("--install-to",
         "install_to"),
        ("--from",
         "from"),
        ("--to",
         "to"),
        ("--home",
         "home"),
        ("--dry-run",
         "dry_run=true"),
    )
    for old, new in replacements:
        rewritten = rewritten.replace(old, new)
    return rewritten


def _mcp_apply_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Rewrite host-facing apply/show wording in a returned payload (#1315)."""
    err = payload.get("error")
    if isinstance(err, str):
        payload["error"] = _mcp_apply_wording(err)
    notes = payload.get("notes")
    if isinstance(notes, list):
        payload["notes"] = [
            _mcp_apply_wording(n) if isinstance(n, str) else n for n in notes]
    elif isinstance(notes, str):
        payload["notes"] = _mcp_apply_wording(notes)
    plan = payload.get("apply_plan")
    if isinstance(plan, dict):
        payload["apply_plan"] = {
            k: (_mcp_apply_wording(v) if isinstance(v, str) else v)
            for k, v in plan.items()
        }
    return payload


def _mcp_algorithm_error_wording(text: str) -> str:
    """Rewrite shared algorithm-name / kind-mismatch CLI hints into Path A tools (#1321).

    ``_unknown_algorithm_message`` and ``kind_mismatch_message`` are shared
    with the CLI, so a refusal says ``(see `agentdescent algorithms list`)``,
    ``(agentdescent algorithms list --kind K)``, ``omit --algorithm``,
    ``agentdescent algorithms run … --kind text --model``, ``agentdescent
    init … --algorithm``, or ``agentdescent demo --kind text --dir``.
    Hosts should call ``list_algorithms`` (with ``kind`` when it is
    known) or ``algorithm_spec`` with ``kind=text``, ``path``, ``cases``,
    and ``model`` and ``base_url``, not a CLI they may not have. The CLI
    ``algorithms show`` / ``run`` / ``init`` wording is unchanged.
    """
    rewritten = text.replace(
        "(see `agentdescent algorithms list`)",
        "(call list_algorithms)",
    )
    rewritten = rewritten.replace(
        "omit --algorithm for the default loop",
        "omit the algorithm for the default recipe",
    )
    rewritten = re.sub(
        r"\(agentdescent algorithms list --kind ([^)]+)\)",
        r"(call list_algorithms with kind=\1)",
        rewritten,
    )

    def _run_retry(match: re.Match[str]) -> str:
        return (
            f"call algorithm_spec with name={match.group(1)}, "
            f"path={match.group(2)}, kind=text, cases, and model and "
            f"base_url (never guess those)"
        )

    rewritten = re.sub(
        r"agentdescent algorithms run (\S+) (.+?) --kind text "
        r"--model <model> \[--base-url <url>\]",
        _run_retry,
        rewritten,
    )

    def _init_retry(match: re.Match[str]) -> str:
        return (
            f"call algorithm_spec with name={match.group(2)}, "
            f"path={match.group(1)}, kind=text, cases, and model and "
            f"base_url (never guess those)"
        )

    rewritten = re.sub(
        r"agentdescent init (.+?) --kind text \.\.\. --algorithm (\S+) "
        r"--model <model> \[--base-url <url>\]",
        _init_retry,
        rewritten,
    )
    rewritten = rewritten.replace(
        "`agentdescent demo --kind text --dir <dir>`",
        "a `demo` call with kind=text",
    )
    # #1333: the #1251 compose note names CLI demo --algorithm / --dir.
    # Path A demo has `algorithm` and no dir field (it writes to the store).
    rewritten = re.sub(
        r"or start from the cases `agentdescent demo --algorithm ([^`]+) --dir <dir>` writes",
        r"or start from the cases a `demo` call with algorithm=\1 writes",
        rewritten,
    )
    return rewritten


def _mcp_gate_wording(text: str) -> str:
    """Rewrite shared plan/start/resume/status CLI hints into Path A tools.

    Covers #1317, #1319, #1323, #1325, #1329, #1331, #1333, #1335.

    ``_missing_cli_messages``, ``_bare_opencode_gateway_messages``,
    ``require_resume_not_quota_exhausted``, kind-guess hints,
    ``_starter_model_warnings``, ``_placeholder_messages``,
    ``text_target_dir_message``, the directory-kind file-target and
    single-skill ``skill_library`` refusals (#1443/#1444),
    ``resolve_kind(..., where="--kind")``,
    the init reporter's worker-selection notes/warnings, and the
    explicit-``agent`` refusals from ``init_agent_unknown`` /
    ``init_agent_mismatch`` are shared with the CLI, so a refusal's
    ``error`` or ``warnings`` (and ``algorithm_spec`` ``notes``) say
    ``see `agentdescent doctor```, ``pass --force``, ``re-run init /
    `algorithms run` with `--model` / `--base-url```, ``re-run with
    `--model` / `--base-url```, ``that `init` wrote``, ``pass --kind``,
    ``use --kind skill_dir / skill_library / agent_dir``, ``use --kind text``,
    ``use --kind skill_dir`` / ``point --kind skill_library``, ``--kind must
    be``, ``override with `--agent <ref>```, ``Run `agentdescent
    doctor` … `--agent <ref>```, ``Export a provider key
    (`agentdescent doctor` …) or pass `--key-env NAME```, ``--agent
    {ref}:``, ``(`agentdescent doctor` lists them)``, ``did you mean
    `--agent {ref}`?``, or ```--agent openai_compatible --model M
    --key-env K```. Hosts should call ``doctor``, ``algorithm_spec``
    with ``model`` and ``base_url``, ``agent``, or ``key_env``,
    ``resume`` with ``force=true``, or pass ``kind``, not a CLI they
    may not have, and should not be told the placeholders came from
    ``init``. The shared #1251 compose note still names
    ``agentdescent demo --algorithm {name} --dir <dir>``; hosts should
    call ``demo`` with ``algorithm``. A stored run error may still name
    ``(`agentdescent doctor`)``; hosts should call ``doctor``. The CLI
    ``plan`` / ``evolve`` / ``resume`` / ``status`` / ``show`` /
    ``diagnose`` / ``algorithms run`` / ``init`` / ``demo`` wording is
    unchanged.
    """
    rewritten = _mcp_empty_store_wording(text)
    replacements = (
        # #1325 / #1329 / #1331: more specific doctor / worker / key /
        # explicit-agent refusal phrases before shorter tokens such as
        # see `agentdescent doctor` or omit --agent.
        ("(`agentdescent doctor` lists them)",
         "(call `doctor` for the list)"),
        # #1335: leftover parenthetical after the "lists them" phrases.
        ("(`agentdescent doctor`)", "(`doctor`)"),
        ("`--agent openai_compatible --model M --key-env K`",
         "re-call algorithm_spec with `agent` openai_compatible, "
         "`model` M, and `key_env` K"),
        ("Export a provider key (`agentdescent doctor` lists the ones it "
         "knows), or pass `--key-env NAME` for one that is set",
         "Export a provider key (call `doctor` for the ones it knows), "
         "or re-call algorithm_spec with `key_env` for one that is set"),
        ("Run `agentdescent doctor`, install a CLI, or re-run with "
         "`--agent <ref>` / edit `agent.ref` before `plan`",
         "Call `doctor`, install a CLI, or re-call algorithm_spec with "
         "`agent` / edit `agent.ref` before `plan`"),
        ("override with `--agent <ref>`",
         "re-call algorithm_spec with `agent`"),
        ("see `agentdescent doctor`", "call `doctor`"),
        ("or omit --agent for the default", "or omit `agent` for the default"),
        ("re-run init / `algorithms run` with `--model` / `--base-url`",
         "call algorithm_spec with `model` and `base_url`"),
        ("re-run with `--model` / `--base-url`",
         "re-call algorithm_spec with `model` and `base_url`"),
        ("pass `--model` / `--base-url`",
         "pass `model` and `base_url`"),
        ("that `init` wrote; put the real value there "
         "(it comes from the user, never guess it)",
         "that algorithm_spec wrote; re-call algorithm_spec with "
         "`model` and `base_url` (the real values come from the user, "
         "never guess them)"),
        ("that `init` wrote", "that algorithm_spec wrote"),
        ("pass --force", "pass force=true"),
        # #1323: more specific --kind phrases before the generic `pass --kind`.
        ("use --kind skill_dir / skill_library / agent_dir",
         "pass `kind` as skill_dir, skill_library, or agent_dir"),
        # #1443 / #1444: starter target checks are shared with the CLI.
        ("or use --kind text to evolve the file as a single prompt",
         "or pass `kind` as text to evolve the file as a single prompt"),
        ("Use --kind skill_dir to evolve this single skill",
         "Pass `kind` as skill_dir to evolve this single skill"),
        ("or point --kind skill_library at a parent library directory",
         "or pass `kind` as skill_library for a parent library directory"),
        ("--kind must be", "kind must be"),
        ("omit --kind or pass --kind skill_dir or --kind skill_library",
         "omit `kind` or pass kind=skill_dir or kind=skill_library"),
        ("omit --kind (the demo picks the text fixture) or pass --kind text",
         "omit `kind` (the demo picks the text fixture) or pass kind=text"),
        ("pass --kind", "pass `kind`"),
    )
    for old, new in replacements:
        rewritten = rewritten.replace(old, new)
    # #1331: dynamic --agent {ref} prefix and "did you mean" after the
    # static example above, so `--agent openai_compatible --model …`
    # is not eaten as a prefix.
    rewritten = re.sub(
        r"did you mean `--agent ([^`]+)`\?",
        r"did you mean `agent` \1?",
        rewritten,
    )
    rewritten = re.sub(r"--agent (\S+):", r"`agent` \1:", rewritten)
    # #1321: unknown-name / kind-mismatch hints still name list / run CLI.
    return _mcp_algorithm_error_wording(rewritten)


def _mcp_text_fields(payload: Dict[str, Any], *keys: str) -> Dict[str, Any]:
    """Rewrite string or list-of-string fields through ``_mcp_gate_wording`` (#1333, #1335).

    ``plan`` already rewrote hard-error text, but compose ``notes`` and
    ``warnings`` (and a successful ``start``'s copy of those notes) were
    returned as the CLI wrote them. Applying the same helper keeps one
    wording pass. Unknown keys, and non-string items, are left alone.
    """
    for key in keys:
        val = payload.get(key)
        if isinstance(val, str):
            payload[key] = _mcp_gate_wording(val)
        elif isinstance(val, list):
            payload[key] = [
                _mcp_gate_wording(item) if isinstance(item, str) else item
                for item in val
            ]
    return payload


def _mcp_stored_run_wording(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Rewrite stored run text that status/show/diagnose return (#1335).

    ``start`` writes compose ``notes`` and later ``error`` / ``stop_detail``
    into ``status.json`` in the shared CLI wording, which is what the CLI
    ``status`` / ``show`` / ``diagnose`` must keep. MCP ``plan`` / ``start``
    already rewrite the fields they return (#1333); a later ``status`` poll,
    ``show``, or ``diagnose`` still returned that stored text unchanged.
    Hosts should see Path A tools/fields. The file on disk is left alone.
    """
    payload = _mcp_text_fields(
        payload, "error", "notes", "stop_detail", "warnings", "note",
        "summary")
    evidence = payload.get("evidence")
    if isinstance(evidence, dict):
        payload["evidence"] = {
            key: (_mcp_gate_wording(val) if isinstance(val, str) else val)
            for key, val in evidence.items()
        }
    return payload


def _with_probe(payload: Dict[str, Any], spec: EvolveSpec) -> Dict[str, Any]:
    """Add the #1048 preflight to a successful ``plan`` when asked (#1094).

    The body is the same ``probe_payload`` the CLI's ``plan --probe`` runs, so
    a host gets the same rows and the same repair instead of a second
    implementation. A refusal prints the contract both surfaces carry
    (#1175): ``ok: false``, ``ready: false``, and ``next`` replaced with that
    repair, so a host following ``next`` must not start a run that cannot work
    and a host porting its check from the CLI reads the same keys. A success
    sets ``next`` to the capped ``start`` only (#1303), so the host is not
    told to probe again and is not left without a cap. When the shared
    repair would name CLI verbs (``plan --probe``, ``agentdescent doctor``),
    MCP rewrites ``next`` (and the failed row's ``next``) into tool language
    (#1309), the same surface split the successful next already has.
    Subscription and quota sentences stay shared because they are already
    tool-neutral. ``probe`` is added only when the caller asked for it --
    plain ``plan`` stays the free call that sends nothing, and has no
    ``ready`` key.
    """
    from .probe import first_failed_next, probe_payload

    result = probe_payload(spec)
    payload["probe"] = result
    payload["ready"] = bool(result.get("ok", True))
    if not payload["ready"]:
        payload["ok"] = False
        payload["next"] = _mcp_probe_failed_next(first_failed_next(result))
        rows = result.get("rows")
        if isinstance(rows, list):
            result["rows"] = [
                {**row, "next": _mcp_probe_failed_next(row["next"])}
                if isinstance(row, dict) and isinstance(row.get("next"), str)
                else row
                for row in rows
            ]
    else:
        payload["next"] = _first_run_next(payload, already_probed=True)
    return payload


def _call_limit_payload(max_calls: Optional[int], max_usd: Optional[float],
                        usd_per_call: Optional[float], *,
                        spent: int = 0) -> Optional[Dict[str, Any]]:
    """The cap an MCP ``plan`` / ``start`` will enforce, or ``None`` (#1184, #1082).

    Validated by the same :func:`~agentdescent.evolvespec.build_call_limit` the
    CLI and the run store use: the reason is the same, while the actionable hint
    belongs to the surface. This one names ``usd_per_call``, the argument the
    host passes in the same tool call -- it has no command line to type
    ``--usd-per-call`` on (#1196). The operator's ceiling is applied with the
    same ``min`` as ``runstore.launch`` / ``execute``: a caller may lower it,
    never raise it, and a caller that names no cap still gets it.

    ``source`` and ``max_calls_requested`` appear only when the ceiling is what
    binds, the same distinction ``AGENTDESCENT_MAX_CALLS_REQUESTED`` carries
    into the child: without them a host cannot tell "the ceiling lowered your 9
    to 2" from "you asked for 2".

    ``spent`` is what this Ticket's earlier runs already charged (``#1082``
    row 2). The ceiling is a Ticket budget, not a per-run number the worker can
    ask for again: the second run of one worker session is clamped to what is
    left, and ``ticket`` reports the arithmetic so the host can show it. A
    worker that runs outside an MCP server -- a plain CLI ``evolve`` -- passes
    no ``spent`` and keeps the per-run ceiling ``runstore.launch`` applies.
    """
    limit = build_call_limit(max_calls=max_calls, max_usd=max_usd,
                             usd_per_call=usd_per_call,
                             usd_hint="usd_per_call in the same tool call")
    ceiling = runstore.operator_max_calls()
    if limit is None and ceiling is None:
        return None
    enforced = None if limit is None else limit.max_calls
    payload: Dict[str, Any] = {"max_calls": enforced,
                              "max_usd": None if limit is None else limit.max_usd}
    if ceiling is not None:
        remaining = max(0, int(ceiling) - max(0, int(spent)))
        if spent > 0:
            # Shape stability: a fresh session's first run hears exactly what it
            # heard before this key existed; only a Ticket with earlier spend
            # reports the arithmetic nobody could otherwise see.
            payload["ticket"] = {"ceiling": int(ceiling), "spent": int(spent),
                                 "remaining": remaining}
        if enforced is None or remaining < enforced:
            # A run that names no cap still gets the ceiling -- and then the
            # reply has to say so, or `start` would look unbounded while it is
            # capped. Same for what earlier runs of this Ticket left.
            payload["max_calls"] = remaining
            payload["source"] = runstore.OPERATOR_MAX_CALLS_ENV
            if max_calls is not None:
                payload["max_calls_requested"] = int(max_calls)
    return payload


def _unreadable_run_error(run_id: str, e: BaseException) -> str:
    """The sentence for a run whose status cannot be read (#1082).

    Fail-closed: a remainder computed over a run nobody can read may already be
    spent. Restoring the status is the way back -- deleting the directory is
    not, because the budget it freed cannot be verified.
    """
    return (f"run {run_id} cannot be accounted: its status cannot be read "
            f"({e}), so this Ticket's spend is unknown; no run may start or "
            "resume until the run store is readable again. Restore a valid "
            "status.json, or start a new server session.")


def _resume_unreadable_status(run_id: str, e: BaseException
                              ) -> Optional[Dict[str, Any]]:
    """The #1082 resume refusal for a damaged status, or ``None`` if it is not.

    ``RunDir._status_from_file`` (#1236) wraps a corrupt or wrong-shape
    ``status.json`` as ``RunStoreError("cannot read run …")``. That is a
    ``RuntimeError``, so the older ``except (ValueError, OSError)`` path in
    ``resume`` no longer sees it and the generic ``RunStoreError`` handler
    would answer with only ``{"error": "cannot read run …"}``, missing
    ``ok: false`` and the "cannot be accounted" sentence the Ticket needs.
    A missing run is a different ``RunStoreError`` and must stay one.
    """
    if isinstance(e, runstore.RunStoreError) and not str(e).startswith(
            "cannot read run "):
        return None
    reason: BaseException = e
    msg = str(e)
    if msg.startswith("cannot read run ") and ": " in msg:
        reason = RuntimeError(msg.split(": ", 1)[1])
    return {"ok": False, "error": _unreadable_run_error(run_id, reason)}


class Tools:
    """The tool bodies, SDK-free. One instance per server, bound to a run store."""

    def __init__(self, store: Optional[str] = None, *,
                 rescan_allow: Optional[Sequence[str]] = None,
                 surface_allow: Optional[Sequence[str]] = None,
                 surface_write_dirs: Optional[Sequence[str]] = None) -> None:
        from .surface_common import (
            surface_allow_from_env, surface_write_dirs_from_env,
        )
        self.store = store
        #: The operator's allowlist for `platform`/`capability` refs. Empty
        #: refuses every ref: the model-filled spec is not the boundary.
        self.surface_allow: Tuple[str, ...] = (
            tuple(surface_allow) if surface_allow is not None
            else surface_allow_from_env())
        #: Where the MCP surfaces may create/overwrite files. The default is the
        #: server's cwd and $AGENTDESCENT_HOME; an explicit empty list refuses.
        self.surface_write_dirs: Tuple[str, ...] = (
            tuple(surface_write_dirs) if surface_write_dirs is not None
            else surface_write_dirs_from_env())
        #: Import prefixes `audit_rescan` may resolve beyond this package. It is
        #: read from the operator's environment and never from a tool call: see
        #: `audit_rescan` for why that distinction is the whole control.
        self.rescan_allow: Tuple[str, ...] = (
            tuple(rescan_allow) if rescan_allow is not None
            else rescan_allow_from_env())
        #: Set by :func:`build_server` on the first tool call, once there is a
        #: live session to borrow. Stays None on a host without sampling, and
        #: `host_model` then fails with a message that says which case it is.
        self.bridge: Any = None
        #: Why there is no bridge, for the `start` payload. Silence here reads
        #: as "the run learned nothing" instead of "it could not ask".
        self.bridge_error: Optional[str] = None
        #: The host's own CLI (`claude_code`, `codex`, `dsh`, `opencode`), from
        #: the name it sent at `initialize`. The fallback route for `host_model`.
        self.host_cli: Optional[str] = None
        #: Runs this server started: one worker session is one Ticket, so the
        #: operator ceiling is spent across them instead of re-granted per run
        #: (#1082 row 2). Empty on a fresh server.
        self._ticket_runs: List[str] = []
        #: Floor of calls each of those runs will have spent before it reports:
        #: for a fresh run the cap it was launched with, for a resumed one what
        #: its ledger already holds plus that cap. Without it a run that has
        #: written no status yet (`calls` and `pending_calls` still 0) lets a
        #: second, overlapping `start` take the same remainder (#1082).
        self._ticket_reserved: Dict[str, int] = {}
        #: One lock around "read the spend -> reserve -> launch -> register":
        #: `start` and `resume` run in worker threads
        #: (`anyio.to_thread.run_sync`), so two of them in the same tick would
        #: otherwise read the same remainder and both take it (#1082).
        self._ticket_lock = threading.Lock()

    def host_model_env(self) -> Dict[str, str]:
        """What a launched run needs to reach the host's model, by either route.

        The bridge when the host can sample; otherwise the name of the host's
        own CLI, which `host_model` runs with the user's real configuration. No
        host measured so far implements sampling, so the second is the one that
        actually carries this feature.
        """
        if self.bridge is not None:
            return self.bridge.env()
        if self.host_cli:
            from .host_sampling import HOST_CLI_ENV

            return {HOST_CLI_ENV: self.host_cli}
        return {}

    def _ticket_spent(self) -> int:
        """Model calls this Ticket's earlier runs already charged (#1082 row 2).

        One worker session is one Ticket (``docs/dsh-super-agent.md``), so the
        operator ceiling is that session's budget: a second ``start`` hears the
        remainder, not the ceiling again. ``pending_calls`` counts as spent
        while a run is still in flight -- work already started is not budget
        the next run may hand out twice. ``self._ticket_reserved`` goes
        further: a run that was launched but has written no status yet holds
        the cap it was started with, so two overlapping starts cannot both take
        the same remainder. A finished run is charged what it used, so an
        under-spending run gives the rest of the Ticket back. A run whose
        status cannot be read is not free: this raises instead of counting it
        as 0, because a remainder computed over a run nobody can read may
        already be spent, and granting it would start the run that breaks the
        ceiling (#1082).
        """
        spent = 0
        for run_id in self._ticket_runs:
            reserved = max(0, int(self._ticket_reserved.get(run_id, 0)))
            try:
                st = runstore.get(run_id, store=self.store).status()
            except (runstore.RunStoreError, ValueError, OSError) as e:
                raise runstore.RunStoreError(
                    _unreadable_run_error(run_id, e)) from e
            charged = int(st.calls) + int(st.pending_calls)
            if st.state in ("done", "failed", "cancelled"):
                spent += charged
            else:
                # Launched, not finished: its cap is already committed.
                spent += max(charged, reserved)
        return spent

    def _ticket_refusal(self, ticket: Dict[str, Any],
                        limit: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """The reply for a spent Ticket, shared by ``start`` and ``resume``.

        One sentence for both entry points: a resumed run would otherwise take
        the full ceiling again, which is the same bypass a second ``start`` was
        (#1082).
        """
        return {"ok": False, "error": (
            f"{runstore.OPERATOR_MAX_CALLS_ENV}={ticket['ceiling']} is "
            f"already spent by this worker's Ticket ({ticket['spent']} "
            f"call{'s' if ticket['spent'] != 1 else ''} over "
            f"{len(self._ticket_runs)} run"
            f"{'s' if len(self._ticket_runs) != 1 else ''}); no run may "
            "start. Start the next Ticket in a new server session, or "
            "raise the ceiling."),
            "call_limit": limit}

    def _ticket_open(self, max_calls: Optional[int], max_usd: Optional[float],
                     usd_per_call: Optional[float], *,
                     prior_calls: int = 0, registered: bool = True,
                     run_id: Optional[str] = None) -> Tuple[
                         Optional[Dict[str, Any]], Optional[int], Optional[Dict[str, Any]]]:
        """``(limit, applied, refusal)`` for one ``start`` / ``resume`` (#1082).

        Caller holds :attr:`_ticket_lock`: the spend read and the reservation
        that follows it have to be one step, or two runs in the same tick both
        take the same remainder. ``applied`` is the enforced number the child is
        started with -- ``min(caller, remaining)``, ``remaining`` when the caller
        named none, the caller's own number with no ceiling, ``None`` when
        neither -- and the refusal is the spent-Ticket reply.

        ``prior_calls`` is the ledger a resumed run already carries, and
        ``registered`` says whether that ledger is already inside ``spent``.

        A run this server started (``registered``) is relaunched with
        ``prior + remaining``: the child counts the ledger it resumes, and the
        ledger is already charged to the Ticket, so this number stays inside the
        ceiling and the reply says exactly what the child was given. A run it
        did not start is not in ``spent``, so adding its ledger would grant the
        ceiling twice over: its grant is the remainder itself, its earlier calls
        counted inside that number, and a ledger that already fills the
        remainder is refused by name instead of relaunched (#1082).

        A run whose status cannot be read refuses here too, with its own
        sentence: that is an unreadable ledger, not a spent one.
        """
        # Both of these raise reasons a host must hear as a refusal, not as a
        # traceback: `start` reaches this under the lock, outside the try that
        # wraps its argument parsing, so an escaping SpecError would bypass the
        # `ok: false` answer the CLI and `plan` already give (#1082, #1196).
        try:
            spent = self._ticket_spent()
        except runstore.RunStoreError as e:
            return None, None, {"ok": False, "error": str(e)}
        try:
            limit = _call_limit_payload(max_calls, max_usd, usd_per_call, spent=spent)
        except SpecError as e:
            return None, None, {"ok": False, "error": str(e)}
        ticket = (limit or {}).get("ticket") or {}
        if ticket.get("remaining") == 0:
            return limit, None, self._ticket_refusal(ticket, limit)
        applied = None if limit is None else limit.get("max_calls")
        if applied is not None and prior_calls > 0:
            if registered:
                applied += max(0, int(prior_calls))
                limit = {**(limit or {}), "max_calls": applied}
            elif int(prior_calls) >= int(applied):
                # Its ledger is not in `spent` and already fills what is left:
                # there is nothing to grant, and relaunching would bill the
                # ceiling a second time (#1082).
                return limit, None, {"ok": False, "error": (
                    f"run {run_id or 'this run'} already carries "
                    f"{int(prior_calls)} call(s); this Ticket has "
                    f"{int(applied)} left. Retry in a new server session, or "
                    "raise the ceiling."), "call_limit": limit}
        return limit, applied, None

    def _ticket_reserve(self, run_id: str, applied: Optional[int],
                        prior_calls: int = 0) -> None:
        """Register a run and the calls it holds until it reports (#1082).

        ``held`` is the grant itself: a registered run was given its ledger
        plus the remainder, an external one only the remainder (its earlier
        calls are counted inside that number). Registering a run this server
        already knows must not list it twice, or the Ticket would charge it
        twice.
        """
        held = max(0, int(applied or 0)) + max(0, int(prior_calls))
        if run_id not in self._ticket_runs:
            self._ticket_runs.append(run_id)
        self._ticket_reserved[run_id] = max(self._ticket_reserved.get(run_id, 0), held)

    def _ticket_env(self, limit: Optional[Dict[str, Any]],
                    max_calls: Optional[int]) -> Dict[str, str]:
        """The child environment, carrying what the caller asked for (#1184).

        Because ``start`` launches the run with the enforced number rather than
        the caller's, ``launch`` cannot recover the request and would stop
        labelling the run ``AGENTDESCENT_MAX_CALLS`` when the ceiling bound it.
        The reply still says so, so the run's own ``stop_detail`` has to as
        well: write the request into the variable that label is read from,
        exactly as ``launch`` does for a per-run clamp ("" = none named).

        When this Ticket already spent part of the ceiling, the number applied
        is the *remainder*, below the ceiling -- and the requested-value rule
        cannot see a clamp there, because nothing equals the ceiling (#1241).
        Carry the applied remainder too, so that run names the ceiling its
        remainder came from instead of looking like a caller's own cap. Only
        that case writes it: an inherited copy is dropped at the detach
        boundary, so a launch that is not a remainder carries nothing.

        A *registered* resume is launched with a third number, its ledger plus
        the remainder (#1247). That number is below the ceiling and is not the
        remainder, so it needs the Ticket's own marker: the child then knows the
        Ticket chose it, and ``launch`` scopes the marker to this run.
        """
        env = self.host_model_env()
        if limit is not None and limit.get("source") == runstore.OPERATOR_MAX_CALLS_ENV:
            env = {**env, runstore.OPERATOR_MAX_CALLS_REQUESTED_ENV:
                   "" if max_calls is None else str(int(max_calls))}
            ticket = limit.get("ticket") or {}
            applied = limit.get("max_calls")
            remaining = ticket.get("remaining")
            if applied is not None and remaining is not None \
                    and int(applied) == int(remaining):
                env[runstore.OPERATOR_MAX_CALLS_REMAINDER_ENV] = str(int(remaining))
            if applied is not None and remaining is not None \
                    and int(applied) > int(remaining):
                env[runstore.OPERATOR_MAX_CALLS_TICKET_ENV] = str(int(applied))
        return env


    # -- read-only -------------------------------------------------------------

    def demo(self, algorithm: Optional[str] = None,
             kind: Optional[str] = None) -> Dict[str, Any]:
        """Zero-key smoke: the MCP form of ``agentdescent demo --json`` (#903)."""
        try:
            payload = demo_payload(algorithm, kind=kind, store=self.store)
        except SpecError as e:
            return {"ok": False, "error": _mcp_demo_error(str(e))}
        # #1307: the shared payload's next (and live-model refusal) name
        # CLI verbs; hosts should call Path A tools instead.
        # #1339: if the temp fixture is outside the write allowlist, name
        # apply with `to` so the host is not sent to a refused call.
        payload["next"] = _mcp_demo_next(
            payload, write_dirs=self.surface_write_dirs)
        return payload

    def doctor(self, home: Optional[str] = None) -> Dict[str, Any]:
        return doctor_report(home=home) if home is not None else doctor_report()

    def list_algorithms(self, kind: Optional[str] = None) -> Dict[str, Any]:
        from . import algorithms
        from .evolvespec import KINDS, SpecError, resolve_kind

        if kind is not None:
            try:
                kind = resolve_kind(kind)
            except SpecError as e:
                extra = ""
                text = str(e)
                if "did you mean" in text:
                    extra = "; " + text.split("; ", 1)[1]
                return {"error": f"unknown kind {kind!r}; choose from {list(KINDS)}{extra}"}
        payload: Dict[str, Any] = {
            "algorithms": [_mcp_algorithm_card(a.describe())
                           for a in algorithms.listing(kind)],
            "surface": "card",
            "note": _mcp_cards_note(algorithms.CARDS_VS_PORTS_NOTE),
        }
        errors = algorithms.external_errors()
        if errors:
            payload["load_errors"] = errors
        if kind == "policy_slot" and not payload["algorithms"]:
            payload["note"] = ("no algorithm applies to kind 'policy_slot': that "
                               "kind evolves a policy slot, and `plan` refuses an "
                               "algorithm for it")
        elif kind is not None and not payload["algorithms"]:
            payload["note"] = (
                f"no Algorithm card applies to kind {kind!r}; omit algorithm for "
                "the default recipe, or pick a card from list_algorithms without "
                "a kind filter (each card lists its kinds). "
                + _mcp_cards_note(algorithms.CARDS_VS_PORTS_NOTE))
        return payload

    def rsi(self, archive: Optional[str] = None, slot: Optional[str] = None,
            stagnation_window: int = 3) -> Dict[str, Any]:
        from .cli import _archive_root
        from .rsi import rsi_report

        try:
            return rsi_report(_archive_root(archive), slot=slot,
                              stagnation_window=stagnation_window).to_dict()
        except Exception as e:  # noqa: BLE001 - a bad archive is a report, not a crash
            return {"error": str(e)}

    def describe_algorithm(self, name: str) -> Dict[str, Any]:
        from . import algorithms

        try:
            return _mcp_algorithm_card(
                algorithms.get(name, where="describe_algorithm").describe())
        except algorithms.AlgorithmError as e:
            return {"error": _mcp_algorithm_error_wording(str(e))}

    def algorithm_spec(self, name: str, path: str, cases: Optional[str] = None,
                       kind: Optional[str] = None,
                       params: Optional[Dict[str, Any]] = None,
                       rounds: Optional[int] = None, workers: Optional[int] = None,
                       agent: Optional[str] = None, model: Optional[str] = None,
                       base_url: Optional[str] = None, key_env: Optional[str] = None,
                       out: Optional[str] = None,
                       usd_per_call: Optional[float] = None) -> Dict[str, Any]:
        """``algorithms run`` over MCP (#723): same checks, same object."""
        from .cli import _public, algorithms_run_payload

        if params is not None and not isinstance(params, dict):
            return {"ok": False, "error": "params must be an object of "
                    "{parameter: value} (see describe_algorithm)"}
        # Passed through as an object, never re-encoded as `--param k=v`
        # strings: that split a key containing `=` and named a CLI flag the
        # host never used (#729). Names are stripped like the CLI's.
        clean: Dict[str, Any] = {}
        for key, value in (params or {}).items():
            pname = key.strip() if isinstance(key, str) else ""
            if not pname:
                return {"ok": False, "error": f"params key {key!r} must be a "
                        "non-empty parameter name (see describe_algorithm)"}
            if pname in clean:
                return {"ok": False, "error": f"params key {pname!r} was given "
                        "more than once"}
            clean[pname] = value
        # The server's cwd is not the host's, so paths are made absolute here.
        # The default spec goes under the write allowlist, not beside the
        # target: the user's file is usually outside the default roots (the
        # server's cwd and $AGENTDESCENT_HOME), so a beside-the-target default
        # was refused on an untouched install (#1108).
        abs_path = os.path.abspath(os.path.expanduser(path))
        abs_cases = (os.path.abspath(os.path.expanduser(cases))
                     if cases is not None else None)
        registered = name
        if out is None:
            from . import algorithms
            from .surface_common import (
                SurfaceError, _inside, default_write_root,
            )

            try:
                registered = algorithms.get(name, where="algorithm_spec").name
            except algorithms.AlgorithmError as e:
                return {"ok": False, "error": _mcp_algorithm_error_wording(str(e))}
            # The description promises no default spec inside a directory
            # target, and after #1108 the root is chosen from the allowlist:
            # when the target is that root, or contains it, the spec landed in
            # the target (#1122). Drop those roots; if none is left, refuse
            # rather than write where the tool says it will not.
            allowed = tuple(root for root in self.surface_write_dirs
                            if str(root).strip())
            usable = tuple(root for root in allowed
                           if not _inside(abs_path, root))
            if allowed and not usable:
                return {"ok": False, "error": (
                    f"every write directory the operator allows is the "
                    f"directory target {abs_path!r} or inside it, so there is "
                    f"no default place for the spec outside the target; add a "
                    f"root outside the target to "
                    f"AGENTDESCENT_SURFACE_WRITE_DIRS, or pass `out` under "
                    f"such a root")}
            try:
                root = default_write_root(usable)
            except SurfaceError as e:
                return {"ok": False, "error": str(e)}
            # ``default_write_root`` prefers the home whenever it lies inside
            # an allowed root, so a home that is the target came back as the
            # root after the filter above (#1122 review). What survives is
            # outside the target, so its first entry is a safe replacement.
            if _inside(abs_path, root):
                root = usable[0]
            out = os.path.join(root, f"agentdescent.{registered}.spec.json")
        else:
            out = os.path.abspath(os.path.expanduser(out))
        # Every other tool that writes a file routes its destination through
        # _check_write; this one passed `out` straight to the CLI helper, so a
        # host could name any path on the server's filesystem -- including one
        # outside AGENTDESCENT_SURFACE_WRITE_DIRS (#1018).
        from .surface_common import SurfaceError

        try:
            self._check_write(out, "out")
        except SurfaceError as e:
            # Actionable, not just the variable name: name a path that works
            # (#1108). The allowed roots come from _check_write's own message.
            hint = ""
            if self.surface_write_dirs:
                example = os.path.join(
                    os.path.abspath(os.path.expanduser(
                        str(self.surface_write_dirs[0]))),
                    f"agentdescent.{registered}.spec.json")
                hint = f"; pass `out` under one of those roots, e.g. {example!r}"
            return {"ok": False, "error": f"{e}{hint}"}
        try:
            obj = algorithms_run_payload(
                name, abs_path, kind=kind, cases=abs_cases, agent=agent,
                model=model, base_url=base_url, key_env=key_env, params=clean,
                out=out, rounds=rounds, workers=workers, usd_per_call=usd_per_call)
        except SpecError as e:
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        result = _public(obj)
        if isinstance(result.get("error"), str):
            # The CLI hint names its positional; here the field is `cases`.
            result["error"] = result["error"].replace(
                "the cases path you passed as the third argument",
                "the `cases` path you passed").replace(
                "pass a cases.jsonl as the third argument "
                "(see `agentdescent algorithms run --help`)", "pass `cases`")
            # #1317 / #1319: a failed plan / kind guess / placeholder
            # refusal still names CLI verbs or attributes placeholders
            # to `init`.
            result["error"] = _mcp_gate_wording(result["error"])
        warns = result.get("warnings")
        if isinstance(warns, list):
            # #1319: starter placeholder warnings say `--model` / `--base-url`.
            # #1325: no-worker-CLI warnings say `agentdescent doctor` / `--agent`.
            # #1329: missing-key warnings say `agentdescent doctor` / `--key-env`.
            result["warnings"] = [
                _mcp_gate_wording(w) if isinstance(w, str) else w
                for w in warns
            ]
        notes = result.get("notes")
        if isinstance(notes, list):
            # #1325: auto-picked-worker notes say `--agent`; hosts have `agent`.
            result["notes"] = [
                _mcp_gate_wording(n) if isinstance(n, str) else n
                for n in notes
            ]
        elif isinstance(notes, str):
            result["notes"] = _mcp_gate_wording(notes)
        if isinstance(result.get("spec"), str):
            # The CLI's legacy `spec` (a path) would read as the dict for start.
            result.pop("spec")
        # #1305: a failed plan inherits the CLI retry (`agentdescent plan
        # … --probe`). Hosts need the plan tool, not a CLI verb.
        # #1319: still-unfilled placeholders are fixed by re-calling this
        # tool with `model` and `base_url`, not by editing the spec and
        # planning.
        if not result.get("ok", True):
            nxt = result.get("next")
            data_step = obj.get("_data_repair")
            if isinstance(data_step, str) and data_step:
                # #1382: the cases file is what needs fixing, not the spec.
                result["next"] = _data_repair_next(
                    data_step, placeholder=bool(
                        _is_placeholder_refusal(result)
                        or "re-run algorithms run with --model" in (nxt or "")))
            elif _is_placeholder_refusal(result):
                result["next"] = _placeholder_refusal_next()
            elif isinstance(obj.get("_call_false_repair"), str) \
                    and obj["_call_false_repair"]:
                # A ref called as a factory that is the callable itself: the
                # repair is `"call": false` in the written spec, in tool wording.
                result["next"] = (
                    obj["_call_false_repair"] + ", then call plan with the "
                    "written spec and probe=true; if that refuses, follow its "
                    "next and do not start")
            elif isinstance(nxt, str) and nxt.startswith("agentdescent plan "):
                result["next"] = _failed_plan_next()
        if result.get("ok", True) and obj.get("_stage") == "done":
            from .evolvespec import load_spec

            result["spec"] = load_spec(obj["spec_path"]).to_dict()
            result["next"] = _first_run_next(
                result,
                lead="show the user this estimate; after their yes, ")
        return result

    def plan(self, spec: Dict[str, Any], usd_per_call: Optional[float] = None,
             budget_usd: Optional[float] = None,
             probe: bool = False, max_calls: Optional[int] = None,
             max_usd: Optional[float] = None) -> Dict[str, Any]:
        try:
            # Relative paths mean "where this server was launched"; the detached
            # run has a different cwd, so they are resolved here, once.
            runstore.require_budget_pair(budget_usd, usd_per_call)
            es = EvolveSpec.from_dict(spec).absolutise()
            payload = plan_payload(es, usd_per_call=usd_per_call,
                                   budget_usd=budget_usd)
            limit = _call_limit_payload(max_calls, max_usd, usd_per_call,
                                        spent=self._ticket_spent())
        except SpecError as e:
            # #1323: compose refusals such as text_target_dir_message still
            # name CLI `--kind`; rewrite here like start already does.
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        except runstore.RunStoreError as e:
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        if limit is not None:
            # What `start` would enforce, so the host can show the number the
            # user is agreeing to -- and the clamped one when a ceiling binds.
            payload["call_limit"] = limit
            # #1252: a spent Ticket has nothing left to grant, and `start`
            # refuses it in one sentence. Answering `ok: true` with
            # `max_calls: 0` described a run the same call cannot launch, so
            # return that refusal -- the same bytes `start` gives, `call_limit`
            # included, or the two surfaces disagree about what was refused.
            ticket = limit.get("ticket") or {}
            if ticket.get("remaining") == 0:
                return self._ticket_refusal(ticket, limit)
        if not payload.get("ok", True):
            # #1317: shared hard-error text names CLI verbs (`agentdescent
            # doctor`, `init` / `algorithms run --model`). Hosts should
            # call Path A tools; rewrite here and leave cli.py for the CLI.
            # #1333: compose notes / warnings (the #1251 demo repair among
            # them) were still the CLI strings; rewrite those too.
            return _mcp_text_fields(payload, "error", "warnings", "notes")
        if not probe:
            # #1296: a host that called plan directly still needs the
            # preflight and the capped start the CLI plan next already names.
            payload["next"] = _first_run_next(payload)
            return _mcp_text_fields(payload, "warnings", "notes")
        return _mcp_text_fields(_with_probe(payload, es), "warnings", "notes")

    def status(self, run_id: Optional[str] = None) -> Any:
        try:
            payload = status_payload(run_id, store=self.store)
        except runstore.RunStoreError as e:
            return {"error": _mcp_empty_store_wording(str(e))}
        if run_id is not None:
            # #1335: stored notes/error still name CLI demo --algorithm /
            # agentdescent doctor; hosts should see Path A wording.
            return _mcp_stored_run_wording(payload)
        # Wrapped, because a bare list serialises to *zero* content blocks when
        # it is empty: an agent asking "what is running?" on a fresh machine got
        # back nothing at all and could not tell that from a call that failed.
        # The CLI prints "no runs under <dir>"; this is the same sentence in the
        # shape a tool returns, and it names the store either way.
        return {"store": runstore.store_path(self.store),
                "runs": [_mcp_stored_run_wording(row) for row in payload]}

    def show(self, run_id: str, diff: bool = True) -> Dict[str, Any]:
        try:
            payload = show_payload(run_id, store=self.store, diff=diff)
        except runstore.RunStoreError as e:
            return {"error": _mcp_apply_wording(str(e))}
        # #1315: the shared apply_plan / refusals name CLI flags
        # (`--to FILE`, `agentdescent apply`). Hosts should use Path A
        # fields; rewrite here and leave cli.py for the CLI.
        # #1335: stored error / stop_detail may still name CLI doctor /
        # demo flags; apply that wording pass too.
        return _mcp_stored_run_wording(_mcp_apply_payload(payload))

    def diagnose(self, run_id: str) -> Dict[str, Any]:
        from .diagnose import diagnose_payload

        try:
            payload = diagnose_payload(run_id, store=self.store).to_dict()
        except runstore.RunStoreError as e:
            return {"error": _mcp_empty_store_wording(str(e))}
        # #1311: the shared payload's recommendations name CLI verbs
        # (`agentdescent show` / `apply --dry-run` / `watch`). Hosts should
        # call Path A tools; rewrite here and leave diagnose.py for the CLI.
        recs = payload.get("recommendations")
        if isinstance(recs, list):
            payload["recommendations"] = _mcp_diagnose_recommendations(
                recs, str(payload.get("run_id") or run_id),
                target=self._run_apply_target(str(payload.get("run_id") or run_id)),
                write_dirs=self.surface_write_dirs)
        # #1335: summary / evidence still quote stored CLI error text.
        return _mcp_stored_run_wording(payload)

    def _run_apply_target(self, run_id: str) -> Optional[str]:
        """The path a bare ``apply`` would write, or None if unknown."""
        try:
            resolved = resolve_run_id(run_id, store=self.store) or run_id
            rd = runstore.get(resolved, store=self.store)
            target = EvolveSpec.from_dict(rd.spec_dict()).target
        except (runstore.RunStoreError, SpecError, OSError, ValueError, TypeError):
            return None
        return target if isinstance(target, str) and target.strip() else None

    # -- side effects -----------------------------------------------------------

    def start(self, spec: Dict[str, Any], budget_usd: Optional[float] = None,
              usd_per_call: Optional[float] = None,
              max_calls: Optional[int] = None,
              max_usd: Optional[float] = None) -> Dict[str, Any]:
        try:
            es = EvolveSpec.from_dict(spec).absolutise()
            comp = compose(es)                # fail here, with the field, not in the child
            # Before create: same rule as CLI -- budget without price must not
            # return ok/started and then fail only in log.txt (#342).
            runstore.require_budget_pair(budget_usd, usd_per_call)
        except SpecError as e:
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        except runstore.RunStoreError as e:
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        if os.environ.get(NESTED_ENV):
            # This server is running inside a worker of another run (the plugin
            # that hosts it is being evolved). The transcript should still show
            # that the host *called* start -- that is what the grader looks for --
            # but nothing may actually run, or every rollout would start a run.
            # The PATH CLI gate stays *after* this stub: nested start must never
            # launch, and the grader-visible refused response must not become
            # ok:false just because the proposed CLI is absent here (#351).
            return {"ok": True, "run_id": "nested-stub", "state": "refused", "nested": True,
                    # The same named reason and sentence the CLI refuses with, so a
                    # host branches on one contract instead of two wordings (#963).
                    "reason": NESTED_REFUSAL, "note": nested_refusal()}
        try:
            # Same gate as plan / CLI evolve: missing CLI must not return ok/running (#346).
            # After the nested stub above so #346 stays fail-closed for real starts.
            require_cli_on_path(es)
        except SpecError as e:
            return {"ok": False, "error": _mcp_gate_wording(str(e))}
        # Same seed+one-round budget warning plan emits (#764); hosts that skip
        # plan still hear that budget_usd only binds between rounds.
        budget_warn = budget_round_overshoot_warning(
            estimate(comp, usd_per_call=usd_per_call), budget_usd, usd_per_call)
        # The gate is one step with the launch it authorises (#1082): `start`
        # runs in a worker thread, so two calls in the same tick would otherwise
        # read the same remainder, both take it, and bill the ceiling twice.
        # Under the lock: read the spend, reserve the cap, hand the child the
        # reserved number (not the caller's, which `launch` clamps only against
        # the full ceiling), then register the run so it holds that number
        # until it reports. The number is `limit`'s enforced one, so the reply
        # and the child cannot disagree; a caller's own `max_usd` stays per run,
        # because the operator ceiling is the only per-Ticket budget.
        with self._ticket_lock:
            limit, applied, refused = self._ticket_open(max_calls, max_usd,
                                                        usd_per_call)
            if refused is not None:
                return refused
            rd = runstore.create(es.to_dict(), store=self.store)
            # Recorded before the child is up, so the reply below and the first
            # `status` poll carry what `plan` said -- a too-small held-out set
            # among it -- instead of an empty list until the child has composed
            # (#414).
            rd.update_status(notes=comp.notes)
            try:
                # The run is a detached process, so a `host_model` reference in
                # the spec resolves there, not here -- it needs the bridge's
                # address in its environment or it has no session to borrow.
                st = runstore.launch(rd, budget_usd=budget_usd,
                                     usd_per_call=usd_per_call,
                                     max_calls=applied, max_usd=max_usd,
                                     env=self._ticket_env(limit, max_calls),
                                     user_max_calls=max_calls)
            except runstore.RunStoreError as e:
                return {"ok": False, "error": _mcp_gate_wording(str(e)), "run_id": rd.run_id,
                        "dir": rd.path}
            self._ticket_reserve(rd.run_id, applied)
        out = {"ok": True, "run_id": rd.run_id, "state": st.state, "pid": st.pid,
                "dir": rd.path, "notes": rd.status().notes,
                # Whether a `host_model` reference in this spec can work. A run
                # that silently could not borrow the session's model would
                # otherwise just look like one that proposed nothing.
                "host_model_available": bool(self.bridge or self.host_cli),
                "host_model_route": ("sampling" if self.bridge
                                     else (self.host_cli or None)),
                **({} if (self.bridge or self.host_cli)
                   else {"host_model_unavailable": self.bridge_error}),
                # Enforced value, and the ceiling that bound it when one did.
                **({"call_limit": limit} if limit is not None else {})}
        if budget_warn:
            out["warnings"] = [budget_warn]
        # #1333: compose notes still name CLI demo --algorithm / --dir.
        return _mcp_text_fields(out, "notes", "warnings")

    def apply(self, run_id: Optional[str] = None, to: Optional[str] = None,
              dry_run: bool = False, backup: bool = True, *,
              source: Optional[str] = None,
              install_to: Optional[str] = None,
              home: Optional[str] = None) -> Dict[str, Any]:
        """Install a run result (`run_id`) or an on-disk artifact (`source` + dest).

        ``source`` is the MCP/`CLI` ``from`` path (campaign ``final_target``, etc.).
        ``run_id`` and ``source`` are mutually exclusive; ``source`` requires
        ``to`` or ``install_to`` (a path or a known host name/alias such as
        ``codex``, ``opencode``, ``dsh``, ``claude-code``; ``grok-bot`` refuses
        writes and returns user-skill save instructions).
        """
        try:
            payload, notes, _ = apply_with_target(
                run_id, to=to, install_to=install_to, source=source,
                store=self.store, home=home, dry_run=dry_run, backup=backup,
                cli_flags=False, check_write=self._check_write)
            if notes:
                existing = payload.get("notes")
                payload["notes"] = (
                    list(existing) + notes if isinstance(existing, list) else notes)
            # #1315: shared refusals and notes name CLI flags / verbs.
            return _mcp_apply_payload(payload)
        except (runstore.RunStoreError, OSError, ValueError) as e:
            return {"error": _mcp_apply_wording(str(e))}

    def cancel(self, run_id: str) -> Dict[str, Any]:
        try:
            run_id = resolve_run_id(run_id, store=self.store) or run_id
            return runstore.cancel(run_id, store=self.store).to_dict()
        except runstore.RunStoreError as e:
            return {"error": _mcp_empty_store_wording(str(e))}

    def resume(self, run_id: str, budget_usd: Optional[float] = None,
               usd_per_call: Optional[float] = None,
               force: bool = False,
               max_calls: Optional[int] = None) -> Dict[str, Any]:
        try:
            # A resumed run gets the *current* bridge: the session that started
            # it is likely gone, and its address with it.
            runstore.require_budget_pair(budget_usd, usd_per_call)
            run_id = resolve_run_id(run_id, store=self.store) or run_id
            # Same gates as CLI resume: a solved run is not relaunched (#900),
            # a run that died on a spent quota is not relaunched into the same
            # 429 (#926, `force` opts out), and an absent plugin host must not
            # relaunch and report running (#370).
            try:
                require_resume_not_solved(run_id, store=self.store)
                if not force:
                    require_resume_not_quota_exhausted(run_id, store=self.store)
                require_resume_host_on_path(run_id, store=self.store)
            except SpecError:
                # The gates refuse with `SpecError`, a `ValueError`: the status
                # is readable and the refusal is decided (solved, quota, host),
                # so it keeps its own sentence instead of becoming "cannot be
                # accounted" (#1082).
                raise
            except (runstore.RunStoreError, ValueError, OSError) as e:
                # These gates read the run's status too. A corrupt one is a
                # refusal with a reason, not a traceback out of `resume`
                # (#1082); a missing run stays a RunStoreError as before.
                refused = _resume_unreadable_status(run_id, e)
                if refused is None:
                    raise
                return refused
            # One gate for both entry points (#1082): a resumed run belongs to
            # this Ticket too, so it is clamped to what is left and charged for
            # what it spends. It already carries a ledger, so the reservation is
            # what that ledger holds plus the cap it is relaunched with -- the
            # number the child gets, for the same reason `start` hands over the
            # enforced one: `launch` clamps only against the full ceiling.
            with self._ticket_lock:
                try:
                    before = runstore.get(run_id, store=self.store).status()
                except SpecError:
                    # Same reason as the gates above: a decided `SpecError`
                    # out of the store is not an unreadable status (#1082).
                    raise
                except (runstore.RunStoreError, ValueError, OSError) as e:
                    refused = _resume_unreadable_status(run_id, e)
                    if refused is None:
                        raise
                    return refused
                prior = int(before.calls) + int(before.pending_calls)
                limit, applied, refused = self._ticket_open(
                    max_calls, None, usd_per_call, prior_calls=prior,
                    registered=run_id in self._ticket_runs, run_id=run_id)
                if refused is not None:
                    return refused
                # A Ticket chose `applied` only when the operator ceiling is
                # what binds it (`source`); then it stays the child's cap, as
                # before (#1375). Otherwise `applied` is this call's own
                # `max_calls` (possibly `prior + max_calls` for a registered
                # run), and the caller's total is what the child enforces.
                ticket_applied = (applied is not None and limit is not None
                                  and limit.get("source")
                                  == runstore.OPERATOR_MAX_CALLS_ENV)
                st = runstore.resume(
                    run_id, store=self.store, budget_usd=budget_usd,
                    usd_per_call=usd_per_call, max_calls=applied,
                    env=self._ticket_env(limit, max_calls),
                    caller_max_calls=max_calls,
                    ticket_applied=ticket_applied)
                # `applied` already carries the ledger when it is bounded; with
                # no ceiling the ledger is all this run holds.
                self._ticket_reserve(run_id, applied,
                                     0 if applied is not None else prior)
            out = st.to_dict()
            if limit is not None:
                out["call_limit"] = limit
            return out
        except (runstore.RunStoreError, SpecError) as e:
            return {"error": _mcp_gate_wording(str(e))}

    # -- resources --------------------------------------------------------------

    def runs_resource(self) -> str:
        return json.dumps([s.to_dict() for s in runstore.list_runs(store=self.store)],
                          indent=2, default=str)

    def rounds_resource(self, run_id: str) -> str:
        try:
            return json.dumps(runstore.get(run_id, store=self.store).rounds(), indent=2,
                              default=str)
        except runstore.RunStoreError as e:
            return json.dumps({"error": str(e)})

    # -- the audit ------------------------------------------------------------
    #
    # These take a JSONL **path**, not a run_id. Nothing writes an audit store
    # into a run directory: `AuditedReward` is built by the caller and points
    # wherever they said, and the resolving process is usually not this one at
    # all -- a wet-lab result comes back next week, to a machine that has only
    # the file. The bodies live in `agentdescent.audit.service` for the same
    # reason the run-store bodies live in `cli`: so they can be driven without
    # an MCP host.

    def audit_status(self, path: str, version: Optional[str] = None) -> Dict[str, Any]:
        from .audit import service

        return service.audit_status(path, version)

    def audit_pending(self, path: str, limit: int = 50,
                      older_than: Optional[float] = None,
                      version: Optional[str] = None,
                      order: str = "dispatched") -> Dict[str, Any]:
        from .audit import service

        return service.audit_pending(path, limit, older_than, version, order)

    def audit_resolve(self, path: str, record_id: str,
                      oracle_score: float) -> Dict[str, Any]:
        from .audit import service

        return service.audit_resolve(path, record_id, oracle_score)

    def audit_recompute(self, path: str, version: Optional[str] = None) -> Dict[str, Any]:
        from .audit import service

        return service.audit_recompute(path, version)

    def audit_scorecard(self, path: str, version: Optional[str] = None,
                        previous: Optional[str] = None,
                        max_false_negative: float = 0.05,
                        verifier_seconds: Optional[float] = None,
                        oracle_seconds: Optional[float] = None) -> Dict[str, Any]:
        from .audit import service

        return service.audit_scorecard(path, version, previous,
                                       max_false_negative, verifier_seconds,
                                       oracle_seconds)

    def audit_rescan(self, path: str, verifier: str,
                     version: Optional[str] = None,
                     pairs: Optional[list] = None) -> Dict[str, Any]:
        """Re-score with another verifier, within the operator's allowlist.

        There is deliberately no ``allow`` parameter. Resolving a reference
        **imports** the module, which runs whatever is at its top level, so the
        allowlist is the boundary between "this server can run the agentdescent
        package" and "this server can run anything importable". A parameter is
        the wrong shape for that: the tool is called by a model, so a widening
        parameter is one the model fills in, and the boundary would be enforced
        by asking it nicely not to. `service.audit_rescan` still takes `allow`
        -- there the caller is the operator, writing a script.
        """
        from .audit import service

        return service.audit_rescan(path, verifier, version,
                                    self.rescan_allow, pairs)

    def audit_drift(self, path: str,
                    versions: Optional[list] = None) -> Dict[str, Any]:
        from .audit import service

        return service.audit_drift(path, versions)

    # -- the meta stack (read-only) ---------------------------------------------
    #
    # The bodies are the CLI's own (`cli.*_payload`), so a tool and the
    # `--json` verb cannot drift apart. None of them writes: a missing archive
    # is an error, never a directory created on the way (#502).

    def safety(self, archive: Optional[str] = None, audit: Optional[str] = None,
               bias_threshold: float = 0.1,
               min_exam: str = "passed") -> Dict[str, Any]:
        from .cli import MetaCommandError, safety_payload

        try:
            return safety_payload(archive, audit=audit,
                                  bias_threshold=bias_threshold, min_exam=min_exam)
        except MetaCommandError as e:
            return {"error": str(e)}

    def portfolio(self, archive: Optional[str] = None, floor: float = 0.05,
                  min_samples: int = 3, grow: float = 0.5, shrink: float = 0.5,
                  cap: Optional[float] = None) -> Dict[str, Any]:
        from .cli import MetaCommandError, portfolio_payload

        try:
            return portfolio_payload(archive, floor=floor, min_samples=min_samples,
                                     grow=grow, shrink=shrink, cap=cap)
        except (MetaCommandError, ValueError) as e:
            return {"error": str(e)}

    def audit_trace(self, run_id: str, archive: Optional[str] = None,
                    meta_audit: Optional[str] = None,
                    inner_audit: Optional[str] = None,
                    bias_threshold: float = 0.1) -> Dict[str, Any]:
        from .cli import MetaCommandError, audit_trace_payload

        try:
            return audit_trace_payload(run_id, archive=archive,
                                       meta_audit=meta_audit,
                                       inner_audit=inner_audit,
                                       bias_threshold=bias_threshold)
        except MetaCommandError as e:
            return {"error": str(e)}

    def traces_digest(self, events: str, *,
                      run_id: Optional[str] = None,
                      task_id: Optional[str] = None,
                      signature: Optional[str] = None,
                      limit: int = 50,
                      max_signatures: int = 20,
                      max_digest_chars: int = 4000) -> Dict[str, Any]:
        from .trace_digest import (
            TraceDigestConfig, TraceDigestError, digest_traces, drilldown,
            load_trace_events,
        )

        try:
            loaded = load_trace_events(events)
            if signature is not None or run_id is not None or task_id is not None:
                return drilldown(
                    loaded, run_id=run_id, task_id=task_id,
                    signature=signature, limit=limit,
                    config=TraceDigestConfig(max_signatures=max_signatures,
                                             max_digest_chars=max_digest_chars))
            return digest_traces(
                loaded, config=TraceDigestConfig(
                    max_signatures=max_signatures,
                    max_digest_chars=max_digest_chars)).to_dict()
        except (TraceDigestError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}

    def release(self, before: Dict[str, float], after: Dict[str, float], *,
                artifact_id: str, artifact_hash: str, key_id: str,
                rules: Optional[Dict[str, Any]] = None,
                lineage: Optional[str] = None,
                parents: Optional[Sequence[str]] = None,
                contamination: str = "unknown",
                approval: str = "unknown",
                risk: Optional[float] = None,
                min_effect: float = 0.0, max_risk: float = 1.0,
                alpha: float = 0.05, seed: int = 0,
                proxy_gains: Optional[Sequence[float]] = None,
                oracle_gains: Optional[Sequence[float]] = None,
                issuer: str = "agentdescent", run_id: str = "",
                kind: str = "skill",
                metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from .release_surface import (
            ReleaseSurfaceError, load_rules, release_payload, resolve_secret,
        )

        try:
            self._check_write(lineage, "lineage")
            policy = load_rules(
                rules, min_effect=min_effect, max_risk=max_risk)
            secret = resolve_secret()
            return release_payload(
                before, after, artifact_id=artifact_id,
                artifact_hash=artifact_hash, key_id=key_id, secret=secret,
                rules=policy, lineage=lineage, parents=parents or (),
                contaminated=contamination, approved=approval, risk=risk,
                min_effect=min_effect, alpha=alpha, seed=seed,
                proxy_gains=proxy_gains, oracle_gains=oracle_gains,
                issuer=issuer, run_id=run_id, kind=kind, metadata=metadata)
        except (ReleaseSurfaceError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}

    def release_verify(self, receipt: str, *,
                       key_id: Optional[str] = None,
                       lineage: Optional[str] = None) -> Dict[str, Any]:
        from .release_surface import ReleaseSurfaceError, verify_release

        try:
            return verify_release(
                receipt, key_id=key_id, lineage=lineage)
        except (ReleaseSurfaceError, OSError, ValueError) as e:
            return {"ok": False, "error": str(e)}

    def _check_write(self, path: Optional[str], name: str) -> Optional[str]:
        from .surface_common import ensure_write_path

        return ensure_write_path(
            path, name=name, allow=self.surface_write_dirs)

    def tenant(self, spec: Dict[str, Any], *, dry_run: bool = False,
               out: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_tenant as surface

        try:
            platform_spec = spec.get("platform") if isinstance(spec, dict) else None
            if isinstance(spec, dict):
                self._check_write(spec.get("registry"), "registry")
            if isinstance(platform_spec, dict):
                self._check_write(
                    platform_spec.get("runs_db") or platform_spec.get("store"),
                    "runs_db")
            if dry_run:
                return surface.tenant_plan(spec, allow=self.surface_allow)
            self._check_write(out, "out")
            return surface.tenant_run(
                spec, out=out, allow=self.surface_allow)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def meta_campaign(self, spec: Dict[str, Any], *, dry_run: bool = False,
                      out: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_meta_campaign as surface

        try:
            self._check_write(spec.get("archive"), "archive")
            self._check_write(spec.get("repo_dir"), "repo_dir")
            if dry_run:
                return surface.meta_campaign_plan(spec, allow=self.surface_allow)
            self._check_write(out, "out")
            return surface.meta_campaign_run_surface(
                spec, out=out, allow=self.surface_allow)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def governed_harness(self, spec: Dict[str, Any], *,
                         dry_run: bool = False,
                         out: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_governed as surface

        try:
            approval = spec.get("approval_store") if isinstance(spec, dict) else None
            if isinstance(approval, dict):
                approval = approval.get("path")
            self._check_write(approval, "approval_store")
            if dry_run:
                return surface.governed_plan(spec, allow=self.surface_allow)
            self._check_write(out, "out")
            return surface.governed_run(
                spec, out=out, allow=self.surface_allow)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def platform(self, spec: Dict[str, Any], *, dry_run: bool = False,
                 out: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_platform as surface
        try:
            if dry_run:
                return surface.platform_plan(spec, allow=self.surface_allow)
            self._check_write(out, "out")
            if isinstance(spec, dict):
                self._check_write(spec.get("runs_db") or spec.get("store"),
                                  "runs_db")
            return surface.platform_run(
                spec, out=out, allow=self.surface_allow)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def platform_status(self, runs_db: str, *,
                        tenant: Optional[str] = None,
                        workspace: Optional[str] = None,
                        run_id: Optional[str] = None,
                        limit: int = 20) -> Dict[str, Any]:
        from . import surface_platform as surface
        try:
            return surface.platform_status(
                runs_db=runs_db, tenant=tenant, workspace=workspace,
                run_id=run_id, limit=limit)
        except Exception as e:  # noqa: BLE001 - a bad path must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def capability(self, spec: Dict[str, Any], *, dry_run: bool = False,
                   out: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_capability as surface
        try:
            if dry_run:
                return surface.capability_plan(spec, allow=self.surface_allow)
            self._check_write(out, "out")
            return surface.capability_run(
                spec, out=out, allow=self.surface_allow)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def ops(self, runs_db: str, tenant: str, workspace: str, *,
            dry_run: bool = False, min_acceptance: float = 0.0,
            max_cost_per_accepted: Optional[float] = None,
            out: Optional[str] = None,
            prometheus: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_ops as surface
        try:
            if dry_run:
                return surface.ops_plan(
                    runs_db=runs_db, tenant=tenant, workspace=workspace)
            self._check_write(out, "out")
            self._check_write(prometheus, "prometheus")
            return surface.ops_publish(
                runs_db=runs_db, tenant=tenant, workspace=workspace,
                min_acceptance=min_acceptance,
                max_cost_per_accepted=max_cost_per_accepted,
                out=out, prometheus=prometheus)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_cycle(
            self, store: Optional[str], records: Any, validation: Any,
            anchors: Any, actions: Any, dim: int, *,
            learning_rate: float = 0.2, l2: float = 1e-3,
            replay_size: int = 1000, min_gain: float = 0.0, seed: int = 0,
            require_anchors: bool = True,
            anchor_tolerance: float = 0.0,
            features: Any = None, k: int = 5) -> Dict[str, Any]:
        from . import surface_experience as surface

        try:
            self._check_write(store, "store")
            return surface.experience_cycle(
                store=store, records=records, validation=validation,
                anchors=anchors, actions=actions, dim=dim,
                learning_rate=learning_rate, l2=l2,
                replay_size=replay_size, min_gain=min_gain, seed=seed,
                require_anchors=require_anchors,
                anchor_tolerance=anchor_tolerance,
                features=features, k=k)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_report(self, store: Optional[str] = None) -> Dict[str, Any]:
        from . import surface_experience as surface
        try:
            return surface.experience_report(store=store)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_ingest(self, store: Optional[str], records: Any) -> Dict[str, Any]:
        from . import surface_experience as surface
        try:
            self._check_write(store, "store")
            return surface.experience_ingest(store=store, records=records)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_recall(self, store: Optional[str], features: Any,
                          k: int = 5) -> Dict[str, Any]:
        from . import surface_experience as surface
        try:
            return surface.experience_recall(
                store=store, features=features, k=k)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_update(
            self, store: Optional[str], validation: Any, anchors: Any,
            actions: Any, dim: int, *, learning_rate: float = 0.2,
            l2: float = 1e-3, replay_size: int = 1000,
            min_gain: float = 0.0, seed: int = 0,
            require_anchors: bool = True,
            anchor_tolerance: float = 0.0) -> Dict[str, Any]:
        from . import surface_experience as surface
        try:
            self._check_write(store, "store")
            return surface.experience_update(
                store=store, validation=validation, anchors=anchors,
                actions=actions, dim=dim, learning_rate=learning_rate, l2=l2,
                replay_size=replay_size, min_gain=min_gain, seed=seed,
                require_anchors=require_anchors,
                anchor_tolerance=anchor_tolerance)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def experience_replay(
            self, source: str, store: Optional[str], pairs: Any,
            actions: Any, dim: int, *, k: int = 5,
            learning_rate: float = 0.2, l2: float = 1e-3,
            replay_size: int = 1000, min_gain: float = 0.0,
            seed: int = 0) -> Dict[str, Any]:
        from . import surface_experience as surface
        try:
            self._check_write(store, "store")
            return surface.experience_replay(
                source=source, store=store, pairs=pairs, actions=actions,
                dim=dim, k=k, learning_rate=learning_rate, l2=l2,
                replay_size=replay_size, min_gain=min_gain, seed=seed)
        except Exception as e:  # noqa: BLE001 - a bad spec must not kill the server
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _context_class():
    """The SDK's ``Context``, whose *annotation* is how a tool asks for a session.

    Injection is by type, not by name: a parameter annotated ``Any`` stays in
    the tool's input schema, and the calling model then sees -- and tries to
    fill -- an argument that is meant to be invisible. Measured: with
    ``ctx: Any`` the `start` schema advertised ``ctx`` alongside ``spec``.
    """
    try:
        from mcp.server.mcpserver import Context  # mcp >= 2
        return Context
    except ImportError:
        from mcp.server.fastmcp import Context  # mcp 1.x
        return Context



def _server_class():
    """mcp 2.x (``MCPServer``) or 1.x (``FastMCP``), whichever is installed."""
    try:
        from mcp.server.mcpserver import MCPServer  # mcp >= 2
        return MCPServer
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP  # mcp 1.x
        return FastMCP
    except ImportError:
        raise ImportError(
            "the MCP server needs the 'mcp' package: pip install \"agentdescent[mcp]\". "
            "The CLI (agentdescent plan / evolve / status ...) works without it.") from None


def build_server(store: Optional[str] = None, *, name: str = "agentdescent",
                 rescan_allow: Optional[Sequence[str]] = None,
                 advanced: Optional[bool] = None):
    """An MCP server with Path A tools by default, or the full set when advanced.

    ``advanced=None`` reads :data:`ADVANCED_ENV` (``AGENTDESCENT_MCP_ADVANCED``).
    Path A is demo (zero-key smoke) → doctor → plan → start → status/show →
    apply (+ cancel/resume, diagnose, list/describe/algorithm_spec). Satellite
    tools keep the same names/contracts when advanced is on (#803).
    """
    if advanced is None:
        advanced = advanced_from_env()
    active = set(TOOL_DESCRIPTIONS) if advanced else set(PATH_A_TOOLS)
    server_cls = _server_class()
    # `version` only where the constructor takes it: mcp 2.x does, and without it
    # `initialize` answers with an empty string, so every host that shows the
    # server's version shows a blank. mcp 1.x routes unknown keywords into its
    # `Settings` model, where an unexpected one is an error, not a no-op.
    extra: Dict[str, Any] = {}
    if "version" in inspect.signature(server_cls.__init__).parameters:
        extra["version"] = __version__
    path_a_line = (
        "Path A (default tools): demo (optional zero-key smoke) -> doctor -> "
        "write an EvolveSpec -> plan (show the "
        "user) -> start -> status (once a round) -> show -> ask -> apply; "
        "list_algorithms / describe_algorithm / algorithm_spec when naming a method; "
        "cancel / resume / diagnose as needed."
    )
    advanced_line = (
        " Advanced tools (audit_*, release, platform, experience, …) are also "
        "registered on this server."
        if advanced else
        " Advanced tools (audit_*, release, platform, experience, …) are hidden; "
        "set AGENTDESCENT_MCP_ADVANCED=1 on the server to expose them."
    )
    server = server_cls(name, **extra, instructions=(
        "AgentDescent evolves skills, agent definitions, prompts, code and host plugins "
        "against examples with a parallel, merge-based optimiser. " + path_a_line
        + advanced_line))
    t = Tools(store, rescan_allow=rescan_allow)

    def maybe_tool(tool_name: str):
        """Register ``tool_name`` only when it is in the active discovery set."""
        def deco(fn):
            if tool_name in active:
                return server.tool(description=TOOL_DESCRIPTIONS[tool_name])(fn)
            return fn
        return deco

    def attach_bridge(ctx: Any, loop: Any) -> None:
        """Stand up the sampling bridge the first time a launching tool runs.

        Not at construction: there is no session until a client connects, and
        the capability that decides whether a bridge is worth having is one the
        client declares at initialise. A tool call is the first moment both
        exist.

        ``loop`` is passed in rather than looked up, because the lookup has to
        happen where a loop is actually running. A **sync** tool body does not
        qualify -- the SDK runs those on a worker thread, where
        ``asyncio.get_running_loop()`` raises "no running event loop" and the
        bridge silently never attached.
        """
        if (t.bridge is not None or t.host_cli is not None) or ctx is None:
            return
        try:
            import shutil

            from . import agents
            from .host_sampling import bridge_for_session, host_cli_for_client

            t.bridge = bridge_for_session(ctx.session, loop)
            if t.bridge is not None:
                return
            t.bridge_error = "this host did not declare the sampling capability"
            # No sampling anywhere yet, so the CLI route is what makes
            # `host_model` usable at all. Which CLI is decided by the name the
            # client sent at `initialize`, and only accepted if it is on PATH --
            # naming a CLI that is not there would turn every reflection into a
            # FileNotFoundError deep inside a detached run.
            params = getattr(ctx.session, "client_params", None)
            # `client_info` on mcp 2.x, `clientInfo` on 1.x -- the wire name is
            # camelCase and only 2.x renamed the Python attribute. Reading one
            # of them silently returned None, and the fallback never fired.
            info = (getattr(params, "client_info", None)
                    or getattr(params, "clientInfo", None))
            factory = host_cli_for_client(getattr(info, "name", None))
            if factory and shutil.which(getattr(agents, factory)().command[0]):
                t.host_cli = factory
                t.bridge_error += f"; falling back to its CLI ({factory})"
        except Exception as e:  # noqa: BLE001 - sampling is a bonus, never a failure
            # Kept, not discarded: a run whose reflector cannot reach the host
            # proposes nothing and looks like a run that simply learned nothing.
            t.bridge, t.bridge_error = None, f"{type(e).__name__}: {e}"

    @maybe_tool("demo")
    def demo(algorithm: Optional[str] = None,
             kind: Optional[str] = None) -> Dict[str, Any]:
        return t.demo(algorithm, kind)

    @maybe_tool("doctor")
    def doctor(home: Optional[str] = None) -> Dict[str, Any]:
        return t.doctor(home)

    @maybe_tool("list_algorithms")
    def list_algorithms(kind: Optional[str] = None) -> Dict[str, Any]:
        return t.list_algorithms(kind)

    @maybe_tool("describe_algorithm")
    def describe_algorithm(name: str) -> Dict[str, Any]:
        return t.describe_algorithm(name)

    @maybe_tool("rsi")
    def rsi(archive: Optional[str] = None, slot: Optional[str] = None,
            stagnation_window: int = 3) -> Dict[str, Any]:
        return t.rsi(archive, slot, stagnation_window)

    @maybe_tool("algorithm_spec")
    def algorithm_spec(name: str, path: str, cases: Optional[str] = None,
                       kind: Optional[str] = None,
                       params: Optional[Dict[str, Any]] = None,
                       rounds: Optional[int] = None, workers: Optional[int] = None,
                       agent: Optional[str] = None, model: Optional[str] = None,
                       base_url: Optional[str] = None, key_env: Optional[str] = None,
                       out: Optional[str] = None,
                       usd_per_call: Optional[float] = None) -> Dict[str, Any]:
        return t.algorithm_spec(name, path, cases, kind, params, rounds, workers,
                                agent, model, base_url, key_env, out, usd_per_call)

    @maybe_tool("plan")
    def plan(spec: Dict[str, Any], usd_per_call: Optional[float] = None,
             budget_usd: Optional[float] = None,
             probe: bool = False, max_calls: Optional[int] = None,
             max_usd: Optional[float] = None) -> Dict[str, Any]:
        return t.plan(spec, usd_per_call, budget_usd, probe, max_calls, max_usd)

    # `start` and `resume` are the two tools that launch a process, so they are
    # the two that take a Context. The annotation is set after the definition
    # and the decorator applied by hand, because the SDK is imported lazily and
    # `Context` cannot be a module-level name here.
    context_cls = _context_class()

    async def start(spec: Dict[str, Any], ctx, budget_usd: Optional[float] = None,
                    usd_per_call: Optional[float] = None,
                    max_calls: Optional[int] = None,
                    max_usd: Optional[float] = None) -> Dict[str, Any]:
        import asyncio

        import anyio.to_thread

        attach_bridge(ctx, asyncio.get_running_loop())
        # The body forks a process, so it stays off the loop the bridge needs.
        return await anyio.to_thread.run_sync(
            lambda: t.start(spec, budget_usd, usd_per_call, max_calls, max_usd))

    start.__annotations__["ctx"] = context_cls
    maybe_tool("start")(start)

    @maybe_tool("status")
    def status(run_id: Optional[str] = None) -> Any:
        return t.status(run_id)

    @maybe_tool("show")
    def show(run_id: str, diff: bool = True) -> Dict[str, Any]:
        return t.show(run_id, diff)

    @maybe_tool("diagnose")
    def diagnose(run_id: str) -> Dict[str, Any]:
        return t.diagnose(run_id)

    # `from` is a Python keyword; expose it as the MCP arg name via pydantic
    # validation_alias so hosts pass `{"from": ..., "to": ...}` like the CLI.
    # Annotation is set after the def (like Context on start/resume) because
    # `from __future__ import annotations` would stringify a local Field import
    # and fail when the SDK evaluates it.
    from pydantic import Field as _Field

    def apply(run_id: Optional[str] = None, to: Optional[str] = None,
              dry_run: bool = False, backup: bool = True,
              from_: Optional[str] = None,
              install_to: Optional[str] = None,
              home: Optional[str] = None) -> Dict[str, Any]:
        return t.apply(run_id, to, dry_run, backup, source=from_,
                       install_to=install_to, home=home)

    apply.__annotations__["from_"] = Annotated[
        Optional[str],
        _Field(validation_alias="from", serialization_alias="from")]
    maybe_tool("apply")(apply)

    @maybe_tool("cancel")
    def cancel(run_id: str) -> Dict[str, Any]:
        return t.cancel(run_id)

    async def resume(run_id: str, ctx, budget_usd: Optional[float] = None,
                     usd_per_call: Optional[float] = None,
                     force: bool = False,
                     max_calls: Optional[int] = None) -> Dict[str, Any]:
        import asyncio

        import anyio.to_thread

        attach_bridge(ctx, asyncio.get_running_loop())
        return await anyio.to_thread.run_sync(
            lambda: t.resume(run_id, budget_usd, usd_per_call, force,
                             max_calls))

    resume.__annotations__["ctx"] = context_cls
    maybe_tool("resume")(resume)

    @maybe_tool("audit_status")
    def audit_status(path: str, version: Optional[str] = None) -> Dict[str, Any]:
        return t.audit_status(path, version)

    @maybe_tool("audit_pending")
    def audit_pending(path: str, limit: int = 50, older_than: Optional[float] = None,
                      version: Optional[str] = None,
                      order: str = "dispatched") -> Dict[str, Any]:
        return t.audit_pending(path, limit, older_than, version, order)

    @maybe_tool("audit_resolve")
    def audit_resolve(path: str, record_id: str, oracle_score: float) -> Dict[str, Any]:
        return t.audit_resolve(path, record_id, oracle_score)

    @maybe_tool("audit_recompute")
    def audit_recompute(path: str, version: Optional[str] = None) -> Dict[str, Any]:
        return t.audit_recompute(path, version)

    @maybe_tool("audit_scorecard")
    def audit_scorecard(path: str, version: Optional[str] = None,
                        previous: Optional[str] = None,
                        max_false_negative: float = 0.05,
                        verifier_seconds: Optional[float] = None,
                        oracle_seconds: Optional[float] = None) -> Dict[str, Any]:
        return t.audit_scorecard(path, version, previous, max_false_negative,
                                 verifier_seconds, oracle_seconds)

    @maybe_tool("audit_rescan")
    def audit_rescan(path: str, verifier: str, version: Optional[str] = None,
                     pairs: Optional[list] = None) -> Dict[str, Any]:
        return t.audit_rescan(path, verifier, version, pairs)

    @maybe_tool("audit_drift")
    def audit_drift(path: str, versions: Optional[list] = None) -> Dict[str, Any]:
        return t.audit_drift(path, versions)

    @maybe_tool("safety")
    def safety(archive: Optional[str] = None, audit: Optional[str] = None,
               bias_threshold: float = 0.1, min_exam: str = "passed") -> Dict[str, Any]:
        return t.safety(archive, audit, bias_threshold, min_exam)

    @maybe_tool("release")
    def release(before: Dict[str, float], after: Dict[str, float],
                artifact_id: str, artifact_hash: str, key_id: str,
                rules: Optional[Dict[str, Any]] = None,
                lineage: Optional[str] = None,
                parents: Optional[Sequence[str]] = None,
                contamination: str = "unknown",
                approval: str = "unknown",
                risk: Optional[float] = None,
                min_effect: float = 0.0, max_risk: float = 1.0,
                alpha: float = 0.05, seed: int = 0,
                proxy_gains: Optional[Sequence[float]] = None,
                oracle_gains: Optional[Sequence[float]] = None,
                issuer: str = "agentdescent", run_id: str = "",
                kind: str = "skill",
                metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return t.release(
            before, after, artifact_id=artifact_id,
            artifact_hash=artifact_hash, key_id=key_id, rules=rules,
            lineage=lineage, parents=parents, contamination=contamination,
            approval=approval, risk=risk, min_effect=min_effect,
            max_risk=max_risk, alpha=alpha, seed=seed,
            proxy_gains=proxy_gains, oracle_gains=oracle_gains,
            issuer=issuer, run_id=run_id, kind=kind, metadata=metadata)

    @maybe_tool("release_verify")
    def release_verify(receipt: str, key_id: Optional[str] = None,
                       lineage: Optional[str] = None) -> Dict[str, Any]:
        return t.release_verify(
            receipt, key_id=key_id, lineage=lineage)

    @maybe_tool("tenant")
    def tenant(spec: Dict[str, Any], dry_run: bool = False,
               out: Optional[str] = None) -> Dict[str, Any]:
        return t.tenant(spec, dry_run=dry_run, out=out)

    @maybe_tool("meta_campaign")
    def meta_campaign(spec: Dict[str, Any], dry_run: bool = False,
                      out: Optional[str] = None) -> Dict[str, Any]:
        return t.meta_campaign(spec, dry_run=dry_run, out=out)

    @maybe_tool("governed_harness")
    def governed_harness(spec: Dict[str, Any], dry_run: bool = False,
                         out: Optional[str] = None) -> Dict[str, Any]:
        return t.governed_harness(spec, dry_run=dry_run, out=out)

    @maybe_tool("platform")
    def platform(spec: Dict[str, Any], dry_run: bool = False,
                 out: Optional[str] = None) -> Dict[str, Any]:
        return t.platform(spec, dry_run=dry_run, out=out)

    @maybe_tool("platform_status")
    def platform_status(runs_db: str, tenant: Optional[str] = None,
                        workspace: Optional[str] = None,
                        run_id: Optional[str] = None,
                        limit: int = 20) -> Dict[str, Any]:
        return t.platform_status(
            runs_db, tenant=tenant, workspace=workspace,
            run_id=run_id, limit=limit)

    @maybe_tool("capability")
    def capability(spec: Dict[str, Any], dry_run: bool = False,
                   out: Optional[str] = None) -> Dict[str, Any]:
        return t.capability(spec, dry_run=dry_run, out=out)

    @maybe_tool("ops")
    def ops(runs_db: str, tenant: str, workspace: str,
            dry_run: bool = False, min_acceptance: float = 0.0,
            max_cost_per_accepted: Optional[float] = None,
            out: Optional[str] = None,
            prometheus: Optional[str] = None) -> Dict[str, Any]:
        return t.ops(
            runs_db, tenant, workspace, dry_run=dry_run,
            min_acceptance=min_acceptance,
            max_cost_per_accepted=max_cost_per_accepted,
            out=out, prometheus=prometheus)

    @maybe_tool("experience_cycle")
    def experience_cycle(store: Optional[str], records: Any,
                         validation: Any = None, anchors: Any = None,
                         actions: Any = None, dim: int = 0,
                         learning_rate: float = 0.2, l2: float = 1e-3,
                         replay_size: int = 1000, min_gain: float = 0.0,
                         seed: int = 0, require_anchors: bool = True,
                         anchor_tolerance: float = 0.0,
                         features: Any = None,
                         k: int = 5) -> Dict[str, Any]:
        return t.experience_cycle(
            store, records, validation, anchors, actions, dim,
            learning_rate=learning_rate, l2=l2, replay_size=replay_size,
            min_gain=min_gain, seed=seed, require_anchors=require_anchors,
            anchor_tolerance=anchor_tolerance, features=features, k=k)

    @maybe_tool("experience_report")
    def experience_report(store: Optional[str] = None) -> Dict[str, Any]:
        return t.experience_report(store)

    @maybe_tool("experience_ingest")
    def experience_ingest(store: Optional[str], records: Any) -> Dict[str, Any]:
        return t.experience_ingest(store, records)

    @maybe_tool("experience_recall")
    def experience_recall(store: Optional[str], features: Any,
                          k: int = 5) -> Dict[str, Any]:
        return t.experience_recall(store, features, k)

    @maybe_tool("experience_update")
    def experience_update(store: Optional[str], validation: Any, anchors: Any,
                          actions: Any, dim: int,
                          learning_rate: float = 0.2, l2: float = 1e-3,
                          replay_size: int = 1000, min_gain: float = 0.0,
                          seed: int = 0, require_anchors: bool = True,
                          anchor_tolerance: float = 0.0) -> Dict[str, Any]:
        return t.experience_update(
            store, validation, anchors, actions, dim,
            learning_rate=learning_rate, l2=l2, replay_size=replay_size,
            min_gain=min_gain, seed=seed, require_anchors=require_anchors,
            anchor_tolerance=anchor_tolerance)

    @maybe_tool("experience_replay")
    def experience_replay(source: str, store: Optional[str], pairs: Any,
                          actions: Any, dim: int, k: int = 5,
                          learning_rate: float = 0.2, l2: float = 1e-3,
                          replay_size: int = 1000, min_gain: float = 0.0,
                          seed: int = 0) -> Dict[str, Any]:
        return t.experience_replay(
            source, store, pairs, actions, dim, k=k,
            learning_rate=learning_rate, l2=l2, replay_size=replay_size,
            min_gain=min_gain, seed=seed)

    @maybe_tool("portfolio")
    def portfolio(archive: Optional[str] = None, floor: float = 0.05,
                  min_samples: int = 3, grow: float = 0.5, shrink: float = 0.5,
                  cap: Optional[float] = None) -> Dict[str, Any]:
        return t.portfolio(archive, floor, min_samples, grow, shrink, cap)

    @maybe_tool("audit_trace")
    def audit_trace(run_id: str, archive: Optional[str] = None,
                    meta_audit: Optional[str] = None, inner_audit: Optional[str] = None,
                    bias_threshold: float = 0.1) -> Dict[str, Any]:
        return t.audit_trace(run_id, archive, meta_audit, inner_audit, bias_threshold)

    @maybe_tool("traces_digest")
    def traces_digest(events: str, run_id: Optional[str] = None,
                      task_id: Optional[str] = None,
                      signature: Optional[str] = None, limit: int = 50,
                      max_signatures: int = 20,
                      max_digest_chars: int = 4000) -> Dict[str, Any]:
        return t.traces_digest(
            events, run_id=run_id, task_id=task_id, signature=signature,
            limit=limit, max_signatures=max_signatures,
            max_digest_chars=max_digest_chars)

    @server.resource("agentdescent://runs", mime_type="application/json",
                     description="Every run in the store, newest first, with its status.")
    def runs() -> str:
        return t.runs_resource()

    @server.resource("agentdescent://runs/{run_id}/rounds", mime_type="application/json",
                     description="One run's rounds as they completed: reward, commits, reasons.")
    def rounds(run_id: str) -> str:
        return t.rounds_resource(run_id)

    return server


#: Transports ``agentdescent mcp --transport`` accepts. stdio is what hosts that
#: spawn a subprocess speak; streamable-http is for hosts that only take a URL
#: (Grok Bot's custom MCP connectors, other remote hosts) behind a tunnel.
TRANSPORTS = ("stdio", "streamable-http")
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8000
#: One-line reason when the installed SDK predates streamable-http (mcp < 1.8).
STREAMABLE_HTTP_REQUIRES = (
    'streamable-http needs mcp>=1.8; this install cannot serve it. '
    'Upgrade with: pip install -U "mcp>=1.8", or use --transport stdio.'
)


def is_loopback_host(host: str) -> bool:
    """True when ``host`` only accepts connections from this machine."""
    h = (host or "").strip().strip("[]").lower()
    if h == "localhost":
        return True
    try:
        import ipaddress
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


class HttpTokenMissing(RuntimeError):
    """``--http-token-env`` named an environment variable that is unset or empty."""


def http_token(env_name: Optional[str]) -> Optional[str]:
    """The bearer token for streamable-http, read from ``env_name`` in the environment.

    ``None`` means no gate was asked for. A named variable that is unset or
    empty raises :class:`HttpTokenMissing` instead: an empty variable must fail
    closed, not quietly start an unauthenticated server. The value is only ever
    compared (:func:`secrets.compare_digest`) and handed to the ASGI gate -- it
    is never printed, logged, or put in a URL.
    """
    name = (env_name or "").strip()
    if not name:
        return None
    value = os.environ.get(name) or ""
    if not value.strip():
        raise HttpTokenMissing(
            f"--http-token-env {name} is not set (or is empty); export the bearer "
            "token in that variable -- it is never read from the command line")
    return value


def _bearer_guard(app: Any, token: str) -> Any:
    """Wrap an ASGI app so only ``Authorization: Bearer <token>`` reaches it.

    The gate is outside ``streamable_http_app()``, so a request without the
    header is answered 401 before the MCP layer sees it at all: no session is
    created, ``initialize`` never runs and ``tools/list`` cannot enumerate.
    Lifespan scopes pass through untouched -- the SDK app starts its session
    manager there.
    """

    expected = f"Bearer {token}".encode("utf-8")
    denied = json.dumps({"error": "unauthorized"}).encode("utf-8")

    async def guarded(scope, receive, send):
        if scope.get("type") != "http":
            await app(scope, receive, send)
            return
        sent = dict(scope.get("headers") or []).get(b"authorization", b"")
        # Constant-time: a plain != on a secret leaks its prefix under timing,
        # which is why host_sampling.SamplingBridge compares this way too.
        if not secrets.compare_digest(sent, expected):
            await send({"type": "http.response.start", "status": 401, "headers": [
                (b"content-type", b"application/json"),
                (b"www-authenticate", b'Bearer realm="agentdescent"'),
                (b"content-length", str(len(denied)).encode("ascii")),
            ]})
            await send({"type": "http.response.body", "body": denied})
            return
        await app(scope, receive, send)

    return guarded


def _http_asgi_app(server: Any, host: str) -> Any:
    """``streamable_http_app()``: the ASGI entry the SDK ``run`` helpers hide.

    ``serve`` needs it when a token is configured, because ``run`` takes no
    middleware. Both SDK majors expose it; only mcp 2.x takes ``host``, which is
    where it decides DNS-rebinding protection.
    """
    factory = getattr(server, "streamable_http_app", None)
    if factory is None:
        raise RuntimeError(STREAMABLE_HTTP_REQUIRES)
    if "host" in inspect.signature(factory).parameters:  # mcp >= 2
        return factory(host=host)
    return factory()


def _serve_with_token(server: Any, *, host: str, port: int, token: str) -> None:
    """Serve the gated ASGI app. ``uvicorn`` is a Requires-Dist of mcp 1.8 and 2.x."""
    import uvicorn

    uvicorn.run(_bearer_guard(_http_asgi_app(server, host), token),
                host=host, port=port)


def serve(store: Optional[str] = None, *, transport: str = "stdio",
          host: str = DEFAULT_HTTP_HOST, port: int = DEFAULT_HTTP_PORT,
          advanced: Optional[bool] = None,
          http_token_env: Optional[str] = None) -> None:
    """Serve until the host closes the pipe (stdio) or the process is stopped.

    ``streamable-http`` listens on ``host:port`` at ``/mcp``. The host/port go
    where each SDK generation reads them: mcp 2.x takes them as keywords to
    ``run``; mcp 1.x's ``FastMCP`` reads them from ``server.settings``. Callers
    are responsible for the loopback check (the CLI refuses a non-loopback host
    without ``--allow-remote``): ``start`` and ``apply`` write to disk.

    ``http_token_env`` names the environment variable holding a bearer token.
    When it is set, every HTTP request must carry ``Authorization: Bearer
    <token>``; see :func:`http_token` for why an empty variable refuses to
    start. stdio has no headers, so the CLI rejects the pair instead.
    """
    if transport not in TRANSPORTS:
        raise ValueError(f"unknown transport {transport!r}; expected one of {TRANSPORTS}")
    server = build_server(store, advanced=advanced)
    if transport == "stdio":
        server.run("stdio")
        return
    # mcp 1.2–1.7 accept only stdio/sse; ``run("streamable-http")`` raises an
    # opaque SDK ValueError. ``run_streamable_http_async`` appears in 1.8.0.
    runner = getattr(server, "run_streamable_http_async", None)
    if runner is None:
        raise RuntimeError(STREAMABLE_HTTP_REQUIRES)
    params = inspect.signature(runner).parameters
    modern = "host" in params and "port" in params  # mcp >= 2
    if not modern:  # mcp 1.x FastMCP (>= 1.8)
        server.settings.host = host
        server.settings.port = port
        # mcp 1.x decides DNS-rebinding protection in the constructor, from the
        # host it was built with (loopback by default): it pins allowed Host
        # headers to 127.0.0.1/localhost/[::1]. Changing settings.host later does
        # not undo that, so a non-loopback bind (``--allow-remote``) would answer
        # every remote request 421. Mirror what the constructor itself does for a
        # non-loopback host and drop the loopback-only pin.
        if not is_loopback_host(host) and getattr(server.settings, "transport_security", None):
            server.settings.transport_security = None
    token = http_token(http_token_env)
    if token is not None:
        _serve_with_token(server, host=host, port=port, token=token)
        return
    if modern:
        server.run("streamable-http", host=host, port=port)
    else:
        server.run("streamable-http")
