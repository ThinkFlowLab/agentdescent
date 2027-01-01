"""Where a run lives when the caller is not waiting for it.

A run started from an agent session outlives the tool call that started it: MCP
tool calls time out in seconds, hosts restart their servers between sessions, and
an evolution takes minutes to hours. So a run is a **directory** plus a
**detached process**, and every question about it is answered from the
directory::

    ~/.agentdescent/runs/<run_id>/
        spec.json        what was asked (an EvolveSpec)
        status.json      state, round, best reward, calls, pid -- rewritten atomically
        rounds.jsonl     one RoundInfo per line, as they complete
        result.json      EvolutionResult.save() when the run ends
        tree/            the evolved directory, materialised (directory kinds)
        ledger/          the git ledger; repo_path= to evolve(), which is what resume is
        ledger/trajectories/  one record per rollout (task, output, reward) unless
                         the spec sets record_rollouts: false; `show` reads it
        log.txt          stdout + stderr of the detached process

Three decisions, and why:

**A process, not a thread.** The MCP server that starts a run is itself a child
of the host and dies with it. A thread would take the run down; a process with
its own session (``start_new_session``) does not, and its process group is also
what :func:`cancel` signals, so the worker agents it spawned die with it.

**Status is written atomically, from the ``on_round`` hook.** A reader can arrive
at any moment, so the file is replaced (``os.replace``), never appended in
place. The hook is the engine's own progress seam; nothing here polls the engine.

**Resume is the ledger.** ``evolve(repo_path=<run>/ledger)`` resumes a ledger
that exists, so re-launching the same spec on the same directory continues the
run. Nothing is serialised beyond what the engine already persists.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import warnings
from dataclasses import dataclass, field, asdict
from typing import (Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple)

from .evolution import EvolutionResult, RoundInfo
from .surface_common import scrub_host_env

__all__ = [
    "STATES",
    "serve_http",
    "RunDir",
    "RunStatus",
    "RunStoreError",
    "cancel",
    "create",
    "execute",
    "get",
    "launch",
    "list_runs",
    "require_budget_pair",
    "resume",
    "root",
]

STATES = ("created", "running", "done", "failed", "cancelled")

_ENV_ROOT = "AGENTDESCENT_HOME"


class RunStoreError(RuntimeError):
    """A run directory that is missing, malformed, or in the wrong state."""


#: Raised when ``budget_usd`` / ``--budget`` is set without a per-call price.
#: Shared by CLI, MCP, ``launch``, and ``execute`` so the message never drifts.
_BUDGET_NEEDS_PRICE = (
    "budget_usd needs usd_per_call: the engine counts calls, "
    "and a tool-using agent's price per call is not known in advance"
)


def require_budget_pair(budget_usd: Optional[float],
                        usd_per_call: Optional[float]) -> None:
    """Refuse invalid dollar values and a dollar budget without a per-call price.

    Must run **before** :func:`create` / :func:`launch`: otherwise a detach or
    MCP ``start`` reports success, then ``status`` only shows the generic
    "process ended without reporting" while the real reason sits in ``log.txt``.
    """
    from .evolvespec import SpecError, _cap_value

    for field_name, value in (("budget_usd", budget_usd),
                              ("usd_per_call", usd_per_call)):
        if value is not None:
            try:
                _cap_value(field_name, value, integer=False)
            except SpecError as e:
                raise RunStoreError(str(e)) from None
            except OverflowError:
                raise RunStoreError(
                    f"{field_name}: must be a non-negative finite number") from None
    if budget_usd is not None and not usd_per_call:
        raise RunStoreError(_BUDGET_NEEDS_PRICE)


#: The operator's per-run model-call ceiling (#1082): every run this process
#: starts -- foreground or detached -- is clamped to it. A caller's
#: ``--max-calls`` may lower it, never raise it. Calls only: a dollar ceiling
#: needs a per-call price, and `require_budget_pair` already refuses an
#: un-priced dollar budget rather than guessing one.
OPERATOR_MAX_CALLS_ENV = "AGENTDESCENT_MAX_CALLS"

#: What the caller asked for, carried across the detach boundary (#1082). The
#: child is started with the clamped ``--max-calls``, so without this its
#: ``status`` cannot tell "the ceiling bound the run" from "the caller asked
#: for exactly this". Label only: it never changes what is enforced.
OPERATOR_MAX_CALLS_REQUESTED_ENV = "AGENTDESCENT_MAX_CALLS_REQUESTED"

#: The remainder a Ticket left, carried across the detach boundary (#1241).
#: A Ticket that already spent part of the ceiling launches the next run
#: *below* the ceiling, and there the applied value never equals the ceiling, so
#: the requested-value rule below cannot see that the ceiling bound it: the run
#: printed the same bare ``cap N`` as a caller who asked for that very number.
#: The value is ``<run id>:<n>`` -- the number the parent applied, scoped to the
#: run it applied it to. Only a process that inherited the variable from an
#: ancestor's launch can see a marker naming another run, and that mismatch is
#: what stops it: a self-consistent ``requested``/``remainder`` pair looks
#: exactly like a clamped child from the numbers alone. Label only: it changes
#: nothing enforced.
OPERATOR_MAX_CALLS_REMAINDER_ENV = "AGENTDESCENT_MAX_CALLS_REMAINDER"

#: The number the Ticket itself chose for one launch, carried across the detach
#: boundary (#1247). A run this server started is resumed with ``prior +
#: remaining``, which is neither the ceiling nor the remainder, so neither rule
#: above can see that the Ticket -- not the caller, and not a per-run flag --
#: picked it: the resumed run printed a bare ``cap N`` while the reply it was
#: given said ``source: AGENTDESCENT_MAX_CALLS``. The value is ``<run id>:<n>``
#: for the remainder's reason: it names the run it was applied to, and only the
#: launch that was handed it writes it, so an inherited copy is not evidence
#: about a later run. Label only: it changes nothing enforced.
OPERATOR_MAX_CALLS_TICKET_ENV = "AGENTDESCENT_MAX_CALLS_TICKET"

#: The caller's own call cap for the run, as a total over all its launches,
#: carried from a ``resume`` to the detached child it starts (#1375). The value
#: is ``<run id>:<n>``, run-scoped like the Ticket markers above: the child
#: counts the calls earlier launches made (``status.calls_prior``) against it,
#: and a cap already spent stops the run before its first call. Only ``resume``
#: writes it, and ``launch`` drops an inherited copy.
RESUME_CALLER_CAP_ENV = "AGENTDESCENT_RESUME_CALLER_MAX_CALLS"


def operator_max_calls(environ: Optional[Mapping[str, str]] = None
                       ) -> Optional[int]:
    """The operator's per-run call ceiling, or ``None`` when unset (#1082)."""
    env = os.environ if environ is None else environ
    raw = env.get(OPERATOR_MAX_CALLS_ENV)
    if raw is None or not str(raw).strip():
        return None
    try:
        value = int(str(raw).strip())
    except ValueError:
        value = -1
    if value < 0:
        raise RunStoreError(
            f"{OPERATOR_MAX_CALLS_ENV} must be a non-negative integer, got {raw!r}")
    return value


def _requested_calls() -> Tuple[Optional[int], bool]:
    """``(what the caller asked for, whether the parent recorded it)`` (#1082).

    Label only. A malformed or negative value is ignored rather than refused:
    the child was already started with the clamped argv, and this variable must
    not be able to change anything but the wording of ``stop_detail``. A
    present-but-empty value means "the caller named no cap of its own".
    """
    raw = os.environ.get(OPERATOR_MAX_CALLS_REQUESTED_ENV)
    if raw is None:
        return None, False
    if not str(raw).strip():
        return None, True
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None, False
    return (value, True) if value >= 0 else (None, False)


def _scoped_marker(name: str, run_id: Optional[str]
                   ) -> Tuple[Optional[int], bool]:
    """``(the number a run-scoped handoff marker carries, whether it names this run)``.

    Label only: a malformed value is ignored rather than refused, because the
    child already started with its argv and this must not change anything but
    the wording of ``stop_detail``.

    The value is ``<run id>:<n>`` because the variable is inherited, not scoped:
    a process that was itself launched below its ceiling passes it to every
    later child, and the numbers alone cannot tell that copy from a real handoff
    -- a stale ``requested``/``marker`` pair is self-consistent. A value naming
    another run, or carrying no scope at all, is not evidence about this one
    (#1241, #1247).
    """
    raw = os.environ.get(name)
    if raw is None:
        return None, False
    scope, sep, tail = str(raw).strip().partition(":")
    if not sep or run_id is None or scope != run_id:
        return None, False
    try:
        value = int(tail.strip())
    except ValueError:
        return None, False
    return (value, True) if value >= 0 else (None, False)


def _remainder_calls(run_id: Optional[str] = None
                     ) -> Tuple[Optional[int], bool]:
    """``(the remainder the parent applied to this run, whether it recorded one)``.

    The Ticket's remainder is the grant for a launch it clamped below the
    ceiling; see :data:`OPERATOR_MAX_CALLS_REMAINDER_ENV` for why the value is
    run-scoped (#1241).
    """
    return _scoped_marker(OPERATOR_MAX_CALLS_REMAINDER_ENV, run_id)


def _ticket_calls(run_id: Optional[str] = None
                  ) -> Tuple[Optional[int], bool]:
    """``(the number the Ticket chose for this run, whether it recorded one)``.

    A registered resume is relaunched with ``prior + remaining``, a number that
    is neither the ceiling nor the remainder; see
    :data:`OPERATOR_MAX_CALLS_TICKET_ENV` for why the value is run-scoped and
    why only the launch that was handed it writes it (#1247).
    """
    return _scoped_marker(OPERATOR_MAX_CALLS_TICKET_ENV, run_id)


def _clamped_max_calls(max_calls: Optional[int],
                       run_id: Optional[str] = None
                       ) -> Tuple[Optional[int], bool]:
    """``(max_calls, whether the operator's ceiling is what bound it)`` (#1082).

    In the detached child ``max_calls`` is already the clamped argv value, so
    the parent's record of what the caller asked for is what decides whether
    the ceiling bound the run. ``run_id`` scopes the Ticket's handoff markers
    to the run they were applied to (#1241, #1247).
    """
    cap = operator_max_calls()
    if cap is None:
        return max_calls, False
    if max_calls is None or cap < max_calls:
        return cap, True
    requested, present = _requested_calls()
    remainder, remainder_present = _remainder_calls(run_id)
    if (remainder_present and max_calls is not None
            and max_calls == remainder and max_calls < cap
            and present and (requested is None or requested > max_calls)):
        # The Ticket's remainder lowered the caller's number, so the ceiling
        # bound this run even though the applied value is below it (#1241).
        # The remainder names this run, so an inherited copy -- which names the
        # ancestor it was applied to -- cannot label a run of its own.
        return max_calls, True
    ticket, ticket_present = _ticket_calls(run_id)
    if (ticket_present and max_calls is not None
            and max_calls == ticket and max_calls < cap):
        # The Ticket chose this number for this launch: a registered resume is
        # relaunched with its ledger plus the remainder, so the applied value is
        # neither the ceiling nor the remainder (#1247). The marker names this
        # run, so only the launch that was handed it can make it count.
        return max_calls, True
    # The label follows the clamp, not the variable: only a run whose applied
    # value *is* the ceiling can say the ceiling bound it, so a hand-set or
    # stale request cannot blame a ceiling that never bit (#1082).
    return (max_calls,
            present and max_calls == cap
            and (requested is None or requested > cap))


def root() -> str:
    """``$AGENTDESCENT_HOME/runs`` or ``~/.agentdescent/runs``.

    Outside the repository on purpose: an installed package may be read-only, and
    a run store inside a checkout would be committed by accident."""
    home = os.environ.get(_ENV_ROOT) or "~/.agentdescent"
    # Expanded and absolute (#402): a host config's `env` is not shell-expanded,
    # so `AGENTDESCENT_HOME=~/x` arrives with a literal `~`.
    return os.path.join(_normalise(home), "runs")


def _normalise(path: str) -> str:
    return os.path.abspath(os.path.expanduser(path))


def store_path(store: Optional[str] = None) -> str:
    """The run store a call with ``store=`` actually uses: ``~`` expanded, absolute.

    A literal ``~`` reaches us whenever no shell expands it (an MCP host config's
    ``args``/``env``, a quoted ``--store '~/st'``). Normalising only in
    :class:`RunDir` made ``create`` write under ``$HOME`` while ``list_runs``
    looked in ``./~`` and found nothing (#402)."""
    return _normalise(store) if store else root()


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@dataclass
class RunStatus:
    """The one file a host polls. Small on purpose: it is read once a round."""

    run_id: str
    state: str = "created"
    round: int = 0
    rounds: Optional[int] = None
    best_reward: Optional[float] = None
    last_reward: Optional[float] = None
    #: Held-out reward of the seed before round 0 (#708). ``None`` until the
    #: run finishes scoring it, or when seed scoring failed / predates the field.
    initial_reward: Optional[float] = None
    #: Reward on the test split the run carved out with ``test_frac`` (#843).
    #: ``None`` for a run with no split, or one whose test scoring failed -- so
    #: ``show`` can say "select set only" instead of inventing a number. Never
    #: read by a merge decision.
    test_reward: Optional[float] = None
    committed: int = 0
    #: ``propose`` calls that raised, summed over the rounds so far (#395), and
    #: the first such exception as ``Type: message``. Non-zero with
    #: ``committed == 0`` is a reflector that was never heard, not a run whose
    #: proposals the gate declined.
    propose_errors: int = 0
    propose_error: Optional[str] = None
    calls: int = 0
    #: The call cap this run enforces, written before the first call (#1249).
    #: Without it a live line read ``calls=137`` with no denominator: 137 of 200
    #: and 137 of 20,000 looked the same, though the cap was known before the
    #: run started. ``None`` when the run has no *call* cap (uncapped, or capped
    #: in dollars only), and then omitted from ``to_dict`` so an uncapped run
    #: writes yesterday's file byte for byte -- the shape rule ``stop_detail``
    #: already follows.
    calls_cap: Optional[int] = None
    #: The call cap the **caller** named for this run (`evolve --max-calls`,
    #: MCP `start(max_calls=)`, `resume --max-calls`, MCP
    #: `resume(max_calls=)`), as a total over every launch of the run (#1375).
    #: Not the operator ceiling and not a Ticket's number: those are re-applied
    #: per launch as before. ``None`` when the caller named none, and then
    #: omitted from ``to_dict``.
    user_max_calls: Optional[int] = None
    #: Model calls every launch of this run made, this one included (#1375).
    #: ``calls`` is counted per launch (a resumed child starts its own meter at
    #: 0), except while a resume enforces the caller's own total cap, when it
    #: shows this number. Written when a launch ends and, for a resume, when it
    #: relaunches; omitted when 0.
    calls_total: Optional[int] = None
    #: Work started but not yet finished: actor invocations, and the merge step
    #: (``phase="merge"``). Non-zero means work is in flight even when ``calls``
    #: is still 0 or has stopped moving (long first propose #358; a reflective
    #: merge blocked on a model #380).
    pending_calls: int = 0
    #: Live phase while ``pending_calls`` is non-zero (``propose`` / ``run`` /
    #: ``merge``). Cleared when nothing is pending.
    phase: Optional[str] = None
    rollouts: int = 0
    #: Total tokens consumed (prompt + completion), when the agent reports
    #: them. 0 for an opaque `run`/`propose` with no `usage=` shared — which is
    # why it is an int and not Optional: "not reported" and "reported zero"
    # read the same here, and neither is a state a person acts on.
    tokens: int = 0
    usd: Optional[float] = None
    pid: Optional[int] = None
    started: Optional[float] = None
    updated: Optional[float] = None
    finished: Optional[float] = None
    stop_reason: Optional[str] = None
    #: Which limit fired and what was spent, when ``stop_reason == "budget"``
    #: (#1166). Additive and optional: absent means "no run-level cap tripped",
    #: and an old ``status.json`` without the key reads as ``None``.
    stop_detail: Optional[str] = None
    error: Optional[str] = None
    kind: Optional[str] = None
    target: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        # Shape stability (#1166): a run with no cap must write the same file it
        # wrote before this field existed, so the key is omitted when unset.
        if d.get("stop_detail") is None:
            d.pop("stop_detail", None)
        # Same rule for the live denominator (#1249): no call cap, no key.
        if d.get("calls_cap") is None:
            d.pop("calls_cap", None)
        # Same rule for the caller's own cap and the earlier launches (#1375).
        if d.get("user_max_calls") is None:
            d.pop("user_max_calls", None)
        if not d.get("calls_total"):
            d.pop("calls_total", None)
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RunStatus":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})

    def alive(self) -> bool:
        """Whether the recorded pid is still a live process (POSIX).

        A zombie is not alive: ``kill(pid, 0)`` succeeds on one, so on Linux the
        state letter in ``/proc/<pid>/stat`` is checked as well."""
        if self.pid is None:
            return False
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            with open(f"/proc/{self.pid}/stat") as fh:
                return fh.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
        except OSError:
            return True


def _write_json(path: str, payload: Any) -> None:
    """Replace ``path`` atomically; leave no sibling ``*.tmp`` on failure.

    Encode first so a serializer refusal never creates a file. Write the
    bytes to a unique sibling and ``os.replace``; always remove the sibling
    in ``finally`` so a dump/replace error (or a raised ``default=str``)
    cannot leave an orphan for a host that globs the run directory.

    A link planted at ``path`` is refused before anything is created (#1030):
    ``os.replace`` does not follow the final symlink, so the write would land
    in a fresh regular file and destroy the operator's link while the outside
    target kept its bytes. ``filetree.leaf_problem`` tests the leaf alone, so a
    symlinked run directory above it stays legal.
    """
    from .filetree import leaf_problem

    problem = leaf_problem(path)
    if problem is not None:
        raise RunStoreError(f"cannot write {os.path.abspath(path)}: {problem}")
    # Encode before touching the filesystem — same contract as checkpoint /
    # FileCache / Ledger writes. ``default=str`` keeps Path/UUID notes
    # round-trippable; ``OSError`` from the write still propagates.
    blob = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    tmp = f"{path}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(blob)
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _read_json(path: str) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)



def _finite_or_none(value: Any) -> Any:
    """Replace a non-finite float with ``None``; leave everything else alone.

    ``json.dumps`` with the default ``allow_nan=True`` emits the literal tokens
    ``NaN`` / ``Infinity``, which Python's decoder accepts but browsers'
    ``JSON.parse`` and ``jq`` refuse. A status payload that cannot be parsed
    is a run the panel cannot show.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _sanitize_jsonable(obj: Any) -> Any:
    """Walk a JSON-shaped tree and replace non-finite floats with ``None``."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_jsonable(v) for v in obj]
    return obj


# ---------------------------------------------------------------------------
# the run directory
# ---------------------------------------------------------------------------


#: One re-entrant lock per status file, shared by every `RunDir` for the same
#: path in this process. `update_status` is a read-modify-replace of the whole
#: JSON document, and async / multi-worker runs call it from actor threads
#: (``Usage.on_change``) concurrently with ``on_round``; unserialized, a
#: delayed write can restore stale ``round`` / ``calls`` / ``pending_calls``.
_STATUS_LOCKS: Dict[str, "threading.RLock"] = {}
_STATUS_LOCKS_GUARD = threading.Lock()


def _status_lock(path: str) -> "threading.RLock":
    key = os.path.abspath(path)
    with _STATUS_LOCKS_GUARD:
        lock = _STATUS_LOCKS.get(key)
        if lock is None:
            lock = _STATUS_LOCKS[key] = threading.RLock()
        return lock


@dataclass
class RunDir:
    """One run's directory and the files in it."""

    path: str

    def __post_init__(self) -> None:
        # Absolute, always (#400). The detached launcher runs with this directory
        # as its cwd and is handed `log_path` / `--run-dir` as arguments, so a
        # relative `--store` made `./store/<id>/log.txt` resolve under the run
        # directory and `resume` died before the run started.
        self.path = os.path.abspath(os.path.expanduser(self.path))

    @property
    def run_id(self) -> str:
        return os.path.basename(self.path.rstrip(os.sep))

    def _file(self, name: str) -> str:
        return os.path.join(self.path, name)

    # -- files ---------------------------------------------------------------

    @property
    def spec_path(self) -> str:
        return self._file("spec.json")

    @property
    def status_path(self) -> str:
        return self._file("status.json")

    @property
    def rounds_path(self) -> str:
        return self._file("rounds.jsonl")

    @property
    def result_path(self) -> str:
        return self._file("result.json")

    @property
    def tree_path(self) -> str:
        return self._file("tree")

    @property
    def ledger_path(self) -> str:
        return self._file("ledger")

    @property
    def audit_path(self) -> str:
        """Where a spec's ``audit`` block writes, by default.

        Derived rather than configured, so the ``audit_*`` tools can find a
        run's audit from its id. A run that writes its audit somewhere only the
        caller knows is a run whose audit nobody reads.
        """
        return self._file("audit.jsonl")

    @property
    def log_path(self) -> str:
        return self._file("log.txt")

    @property
    def trajectories_path(self) -> str:
        """Where the engine keeps this run's rollout records (#452)."""
        return os.path.join(self.ledger_path, "trajectories")

    @property
    def candidates_path(self) -> str:
        """The diffs the merger measured, one JSON object per line (#452).

        Beside ``rounds.jsonl``, not under the ledger: a rejected candidate is
        derived data, and putting it in git history would balloon every commit
        and replay transcripts onto every branch.
        """
        return self._file("candidates.jsonl")

    # -- reads ---------------------------------------------------------------

    def spec_dict(self) -> Dict[str, Any]:
        try:
            raw = _read_json(self.spec_path)
        except json.JSONDecodeError as e:
            raise RunStoreError(f"cannot read run {self.run_id!r}: {e}") from None
        if not isinstance(raw, dict):
            raise RunStoreError(
                f"cannot read run {self.run_id!r}: spec.json is not an object")
        return raw

    def _status_from_file(self) -> RunStatus:
        """Load ``status.json``, or raise if it is unreadable (#1236).

        Missing files stay ``FileNotFoundError`` so ``status`` and
        ``update_status`` can keep their existing not-found behaviour.
        A damaged or wrong-shape file becomes ``RunStoreError`` with
        ``cannot read run …``, which MCP already turns into ``{"error": …}``
        and the CLI already prints as exit 2.
        """
        try:
            raw = _read_json(self.status_path)
        except json.JSONDecodeError as e:
            raise RunStoreError(f"cannot read run {self.run_id!r}: {e}") from None
        try:
            if not isinstance(raw, dict):
                raise TypeError("status.json is not an object")
            return RunStatus.from_dict(raw)
        except (TypeError, KeyError, AttributeError, ValueError) as e:
            raise RunStoreError(f"cannot read run {self.run_id!r}: {e}") from None

    def status(self) -> RunStatus:
        try:
            st = self._status_from_file()
        except FileNotFoundError:
            raise RunStoreError(f"{self.run_id}: no status.json; not a run directory") from None
        # A process that died without writing a terminal state -- killed, OOM,
        # machine rebooted -- must not read as "running" forever.
        if st.state == "running" and not st.alive():
            st.state = "failed"
            st.error = (st.error
                        or _error_from_log(self.log_path)
                        or "process ended without reporting (killed, or the machine went away)")
            st.finished = st.finished or st.updated
            _write_json(self.status_path, st.to_dict())
        return st

    def rounds(self) -> List[Dict[str, Any]]:
        """Every well-formed round, in file order.

        A torn or corrupt line (kill mid-write, hand edit, non-JSON token) is
        skipped rather than raised: one bad line must not hide every other
        round from ``status``, MCP, or the loopback panel. Empty / whitespace
        lines are ignored the same way. The file is read as bytes and decoded
        per line, so a tear inside a multi-byte character costs that one line
        rather than raising ``UnicodeDecodeError`` for the whole file.
        """
        try:
            with open(self.rounds_path, "rb") as fh:
                out: List[Dict[str, Any]] = []
                for raw in fh:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        row = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        continue
                    if isinstance(row, dict):
                        out.append(row)
                return out
        except FileNotFoundError:
            return []

    def result(self) -> Optional[EvolutionResult]:
        if not os.path.exists(self.result_path):
            return None
        return EvolutionResult.load(self.result_path)

    def log_tail(self, lines: int = 40) -> str:
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as fh:
                return "".join(fh.readlines()[-lines:])
        except FileNotFoundError:
            return ""

    # -- writes --------------------------------------------------------------

    def status_lock(self) -> "threading.RLock":
        """Re-entrant lock serializing this run's status read-modify-writes
        within the process. Hold it around reading live values (``Usage``)
        *and* the :meth:`update_status` that stores them, so a slower writer
        cannot overwrite a newer snapshot with older numbers."""
        return _status_lock(self.status_path)

    def update_status(self, **changes: Any) -> RunStatus:
        with self.status_lock():
            try:
                st = self._status_from_file()
            except FileNotFoundError:
                st = RunStatus(run_id=self.run_id)
            for k, v in changes.items():
                setattr(st, k, v)
            st.updated = time.time()
            _write_json(self.status_path, st.to_dict())
            return st

    def append_round(self, info: RoundInfo) -> None:
        """Append one round as a single strict-JSON line.

        Non-finite floats become ``null`` and ``allow_nan=False`` so the line
        never carries the non-portable ``NaN`` / ``Infinity`` tokens that
        break the status panel's ``JSON.parse``. Encode before opening the
        file so a serializer refusal cannot leave a torn partial line. If the
        file ends in a fragment with no newline (a process killed mid-write),
        a newline goes first so the fragment stays its own skipped line
        instead of swallowing this round on resume.
        """
        payload = _sanitize_jsonable(asdict(info))
        data = (json.dumps(payload, default=str, allow_nan=False)
                + "\n").encode("utf-8")
        with open(self.rounds_path, "ab+") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() > 0:
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    data = b"\n" + data
            fh.write(data)

    def append_candidates(self, records: Sequence[Dict[str, Any]]) -> None:
        """Append rejected-candidate records as strict-JSON lines (#452)."""
        if not records:
            return
        payload = _sanitize_jsonable(list(records))
        data = "".join(json.dumps(r, default=str, allow_nan=False) + "\n"
                       for r in payload).encode("utf-8")
        with open(self.candidates_path, "ab+") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() > 0:
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    data = b"\n" + data
            fh.write(data)


#: How many rejected candidates one round contributes, and how much of each
#: diff/field is kept. Diagnosis needs the shape of the edit, not a transcript.
CANDIDATES_PER_ROUND = 5
CANDIDATE_DIFF_CHARS = 1200
CANDIDATE_FIELD_CHARS = 300


def _candidate_text(value: Any, limit: int = CANDIDATE_FIELD_CHARS) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit] + "..."


def candidate_records(reports: Sequence[Any], round_index: int) -> List[Dict[str, Any]]:
    """The rejected candidates in one round's merge reports, bounded (#452).

    ``MergeReport.candidate_diff`` is the diff the merger actually measured; a
    rejection used to leave only a counter. Files and a short diff are enough to
    tell "the reflector proposed nothing useful" from "scoring is too strict".
    """
    out: List[Dict[str, Any]] = []
    for rep in reports:
        if len(out) >= CANDIDATES_PER_ROUND:
            break
        if getattr(rep, "committed_version", None) is not None:
            continue
        diff = getattr(rep, "candidate_diff", None)
        if diff is None:
            continue
        ops = getattr(diff, "ops", None) or {}
        try:
            entries = list(ops.items())
        except AttributeError:
            entries = []
        files = sorted(str(path) for path, _ in entries)[:20]
        parts = []
        for path, value in entries[:10]:
            if value is None:
                parts.append(f"- {path} (deleted)")
            else:
                parts.append(f"~ {path}:\n{_candidate_text(value, 400)}")
        out.append({
            "round": round_index,
            "artifact_id": getattr(rep, "artifact_id", ""),
            "diff_id": getattr(diff, "diff_id", ""),
            "outcome": getattr(rep, "category", "") or "rejected",
            "reason": _candidate_text(getattr(rep, "reason", "")),
            "files": files,
            "diff": _candidate_text("\n".join(parts), CANDIDATE_DIFF_CHARS),
            "rationale": _candidate_text(getattr(diff, "rationale", "")),
            "gated_reward": getattr(rep, "prob_improve", None),
        })
    return out


# ---------------------------------------------------------------------------
# the store
# ---------------------------------------------------------------------------


def _new_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


def create(spec_dict: Dict[str, Any], *, run_id: Optional[str] = None,
           store: Optional[str] = None) -> RunDir:
    """Make a run directory and write the spec and an initial status. Runs nothing."""
    base = store_path(store)
    if os.path.exists(base) and not os.path.isdir(base):
        raise RunStoreError(f"cannot create run store {base}: not a directory")
    try:
        os.makedirs(base, exist_ok=True)
    except OSError as e:
        # A read-only HOME, a container without a writable home, or a mistyped
        # --store used to escape as a raw traceback (#907).
        raise RunStoreError(
            f"cannot create run store {base}: {e.strerror or e}") from e
    rid = run_id or _new_id()
    rd = RunDir(os.path.join(base, rid))
    if os.path.exists(rd.path):
        raise RunStoreError(f"run {rid!r} already exists")
    try:
        os.makedirs(rd.path)
    except OSError as e:
        raise RunStoreError(
            f"cannot create run directory {rd.path}: {e.strerror or e}") from e
    _write_json(rd.spec_path, spec_dict)
    rd.update_status(state="created", kind=spec_dict.get("kind"),
                     target=spec_dict.get("target"),
                     rounds=(spec_dict.get("evolve") or {}).get("rounds"))
    return rd


def get(run_id: str, *, store: Optional[str] = None) -> RunDir:
    base = store_path(store)
    rd = RunDir(os.path.join(base, run_id))
    if not os.path.isdir(rd.path):
        raise RunStoreError(f"no run {run_id!r} under {base}")
    return rd


def list_runs(*, store: Optional[str] = None) -> List[RunStatus]:
    """Every run's status, newest first."""
    base = store_path(store)
    if not os.path.isdir(base):
        return []
    out: List[RunStatus] = []
    for name in sorted(os.listdir(base), reverse=True):
        rd = RunDir(os.path.join(base, name))
        if os.path.exists(rd.status_path):
            try:
                out.append(rd.status())
            except (RunStoreError, ValueError):
                continue
    return out


def _python() -> str:
    return sys.executable or "python"


def _child_pythonpath() -> str:
    """Make sure the child can import *this* copy of the package.

    Installed, this is a no-op; from a checkout (`pytest` puts the repo root on
    `sys.path`, `pip` did not) the detached child has neither, and would die on
    its first import with nothing in the store to say why."""
    import agentdescent

    here = os.path.dirname(os.path.dirname(os.path.abspath(agentdescent.__file__)))
    existing = os.environ.get("PYTHONPATH", "")
    return here if not existing else f"{here}{os.pathsep}{existing}"


#: The intermediate that makes the run a grandchild. The parent waits for this
#: one-liner and never for the run, so the run is re-parented to init and reaped
#: there: a child the parent never `wait()`s for is a zombie, and a zombie still
#: answers `kill(pid, 0)`, which read as "running" forever.
_BOOTSTRAP = (
    "import subprocess,sys\n"
    "log=open(sys.argv[1],'a')\n"
    "p=subprocess.Popen(sys.argv[2:],stdin=subprocess.DEVNULL,stdout=log,"
    "stderr=subprocess.STDOUT,start_new_session=True)\n"
    "print(p.pid)\n"
)


def _error_from_log(log_path: str) -> Optional[str]:
    """Best-effort failure reason from a detached child's ``log.txt``.

    Prefers a line the CLI already printed as ``error: …``; otherwise the last
    non-empty line (often the exception after a traceback). Returns ``None`` when
    the log is missing or empty so the caller can keep its generic fallback.
    """
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh if ln.strip()]
    except OSError:
        return None
    if not lines:
        return None
    for line in reversed(lines):
        if line.lower().startswith("error:"):
            return line.split(":", 1)[1].strip()[:2000] or line[:2000]
    return lines[-1][:2000]


def launch(rd: RunDir, *, budget_usd: Optional[float] = None,
           usd_per_call: Optional[float] = None,
           max_calls: Optional[int] = None,
           max_usd: Optional[float] = None,
           env: Optional[Dict[str, str]] = None,
           user_max_calls: Optional[int] = None,
           caller_total_max_calls: Optional[int] = None) -> RunStatus:
    """Start the run as a **detached** process and return at once.

    The run is ``python -m agentdescent.cli run --run-dir <path>``, started by a
    short-lived intermediate so it is a grandchild: in its own session (so it
    survives the parent -- an MCP server the host restarts -- and so
    :func:`cancel` can signal the whole group) and re-parented to init (so it is
    reaped when it ends instead of lingering as a zombie that still looks alive).
    Its stdout and stderr go to ``log.txt``.
    """
    requested_calls = max_calls
    require_budget_pair(budget_usd, usd_per_call)
    from .evolvespec import SpecError, build_call_limit
    # #1196 pins that the unpriced-dollar refusal lands before ``launch``
    # dereferences the run at all, and since #1241 the clamp reads ``rd.run_id``.
    # So the dollar pair is refused on the raw arguments first, and the cap
    # itself is validated after the clamp, on the value that actually applies --
    # as at base, where a float cap above the ceiling clamped down and ran.
    try:
        build_call_limit(max_usd=max_usd, usd_per_call=usd_per_call)
        max_calls, operator_bound = _clamped_max_calls(max_calls, rd.run_id)
        build_call_limit(max_calls=max_calls, max_usd=max_usd,
                         usd_per_call=usd_per_call)
    except SpecError as e:
        raise RunStoreError(str(e)) from None
    st = rd.status()
    if st.state == "running" and st.alive():
        raise RunStoreError(f"{rd.run_id} is already running (pid {st.pid})")
    argv = [_python(), "-m", "agentdescent.cli", "run", "--run-dir", rd.path]
    if budget_usd is not None:
        argv += ["--budget", str(budget_usd)]
    if usd_per_call is not None:
        argv += ["--usd-per-call", str(usd_per_call)]
    # The run-level cap crosses the detach boundary as flags, so the child
    # charges the same way a foreground run does (#1166).
    if max_calls is not None:
        argv += ["--max-calls", str(max_calls)]
    if max_usd is not None:
        argv += ["--max-usd", str(max_usd)]
    # Scrub the merged dict, not just the ambient one: a caller-supplied
    # ``env`` is spread last and could otherwise put ``MCP_*``/``DSH_*`` back
    # into the run after the scrub (#1082). ``PYTHONPATH`` carries no marker
    # prefix, so it survives either way.
    child_env = scrub_host_env({**os.environ, "PYTHONPATH": _child_pythonpath(),
                                **(env or {})})
    # The dataset cache root is resolved against the cwd of whichever process
    # reads it, and the child reads it at ``cwd=rd.path`` -- so an operator's
    # ``AGENTDESCENT_CACHE=cache`` used to name one tree in the CLI and another
    # in the run it started, moving the cache with every run directory (#1280).
    # Only this launch still knows the cwd the value was typed in, so a relative
    # value is spelled absolute here, after the scrub and after the caller's
    # ``env`` is merged; an absolute value is forwarded untouched. Datasets only
    # (#402/#403 normalised the store the same way).
    for knob in ("AGENTDESCENT_CACHE", "XDG_CACHE_HOME"):
        wanted = child_env.get(knob)
        if wanted and not os.path.isabs(os.path.expanduser(wanted)):
            child_env[knob] = os.path.abspath(os.path.expanduser(wanted))
    # The Ticket's handoff markers are inherited, not scoped: a process that was
    # itself launched below its ceiling would hand that number to every later
    # child, and a caller who legitimately asks for exactly that number would be
    # labelled ceiling-clamped (#1241, #1247). The scrub keeps
    # ``AGENTDESCENT_*`` (that is why the requested value works), so these are
    # dropped here and only restored from the ``env`` this launch was given --
    # which is how the MCP server says "the Ticket chose this launch's number" --
    # and restored naming *this* run, because only this launch knows the id the
    # number was applied to.
    child_env.pop(RESUME_CALLER_CAP_ENV, None)
    for marker in (OPERATOR_MAX_CALLS_REMAINDER_ENV,
                   OPERATOR_MAX_CALLS_TICKET_ENV):
        wanted = (env or {}).get(marker)
        child_env.pop(marker, None)
        if wanted is not None:
            child_env[marker] = f"{rd.run_id}:{wanted}"
    if operator_bound:
        # After the scrub, so it survives; label only, nothing here is enforced.
        child_env[OPERATOR_MAX_CALLS_REQUESTED_ENV] = (
            "" if requested_calls is None else str(requested_calls))
    # The caller's own total cap for this run crosses the detach boundary in
    # the run's status, written before the child exists (#1375). Only a resume
    # passes ``caller_total_max_calls``; a fresh launch has no earlier calls.
    before: Dict[str, Any] = {}
    if user_max_calls is not None:
        before["user_max_calls"] = int(user_max_calls)
    if caller_total_max_calls is not None:
        before["user_max_calls"] = int(caller_total_max_calls)
        child_env[RESUME_CALLER_CAP_ENV] = f"{rd.run_id}:{int(caller_total_max_calls)}"
    if before:
        rd.update_status(**before)
    boot = subprocess.run([_python(), "-c", _BOOTSTRAP, rd.log_path, *argv],
                          capture_output=True, text=True, cwd=rd.path, env=child_env)
    if boot.returncode != 0 or not boot.stdout.strip().isdigit():
        raise RunStoreError(f"could not start the run: {boot.stderr.strip()[:500]}")
    pid = int(boot.stdout.strip())
    # A relaunch is a new launch: the previous one's stop is not this one's
    # (#1375). The child writes the cap it enforces before its first call.
    relaunched: Dict[str, Any] = dict(state="running", pid=pid, started=time.time(),
                                      finished=None, error=None, stop_reason=None,
                                      stop_detail=None)
    if caller_total_max_calls is not None:
        # The child only gets there after it has booted and composed the spec,
        # so this reply carried the *previous* launch's denominator:
        # `resume --max-calls 12` on a run stopped at 6/6 answered
        # `running calls=6/6` (`--json`: `calls_cap: 6`, `user_max_calls: 12`).
        # Write the denominator this launch will enforce now, with the same
        # rule the child applies (#1384).
        relaunched["calls_cap"] = _resume_enforced_total(
            rd, int(caller_total_max_calls), max_calls)
    return rd.update_status(**relaunched)


def _spec_call_allowance(rd: RunDir) -> Optional[int]:
    """The per-launch call cap the run's own spec asks for, or ``None``.

    ``compose`` builds it from ``evolve.max_calls`` (``_limit_from_knobs``).
    Read defensively: a spec this cannot read leaves the reply as it was.
    """
    try:
        evolve = rd.spec_dict().get("evolve") or {}
        value = evolve.get("max_calls") if isinstance(evolve, dict) else None
        if value is None or isinstance(value, bool):
            return None
        number = int(value)
        if number < 0 or number != value:
            return None
        return number
    except Exception:  # noqa: BLE001 - advisory; the child validates the spec
        return None


def _resume_enforced_total(rd: RunDir, caller_total: int,
                           launch_max_calls: Optional[int]) -> int:
    """The call cap a resumed launch enforces, as a total over the run (#1375).

    Mirrors ``execute``: the caller's total, lowered to (calls earlier launches
    made + this launch's per-launch allowance) when this launch has one. The
    allowance is the run option / operator ceiling / Ticket number that
    ``launch`` put on the child's argv (already clamped), else the spec's own
    ``evolve.max_calls``.
    """
    allowance = (int(launch_max_calls) if launch_max_calls is not None
                 else _spec_call_allowance(rd))
    if allowance is None:
        return caller_total
    prior = calls_before_relaunch(rd.status())
    return min(caller_total, prior + allowance)


def calls_before_relaunch(st: RunStatus) -> int:
    """Model calls every launch of this run made so far (#1375).

    ``status.calls`` is counted per launch: a resumed child starts its meter at
    0 and overwrites the previous launch's number. ``calls_total`` carries the
    running total across launches; a run from before it existed falls back to
    ``calls``.
    """
    if st.calls_total is not None:
        return int(st.calls_total)
    return int(st.calls or 0)


def resume(run_id: str, *, store: Optional[str] = None,
           caller_max_calls: Optional[int] = None,
           ticket_applied: bool = False,
           **launch_kwargs: Any) -> RunStatus:
    """Re-launch a run on its existing ledger. The engine picks up where it stopped.

    A call cap the caller named for the run is a **total** over all of its
    launches (#1375): ``caller_max_calls`` when this resume names one, else the
    one stored with the run (``status.user_max_calls``). The resumed child
    counts the calls earlier launches made against it, so a cap that is already
    spent stops the run before its first call and says so.

    ``ticket_applied`` says ``max_calls`` is a number the MCP Ticket chose
    (``prior + remaining`` or the remainder). Then the Ticket's number is what
    the child is launched with, as before (#1214, #1244, #1253), and the
    caller's stored cap is left out of it; a cap this resume itself names is
    still the caller's total.
    """
    # Refuse invalid dollar values before touching the previous run's status.
    require_budget_pair(launch_kwargs.get("budget_usd"),
                        launch_kwargs.get("usd_per_call"))
    rd = get(run_id, store=store)
    st = rd.status()
    if st.state == "running" and st.alive():
        raise RunStoreError(f"{run_id} is still running (pid {st.pid})")
    if caller_max_calls is not None:
        from .evolvespec import SpecError, build_call_limit

        try:
            build_call_limit(max_calls=caller_max_calls)
        except SpecError as e:
            raise RunStoreError(str(e)) from None
        caller_max_calls = int(caller_max_calls)
    prior = calls_before_relaunch(st)
    if caller_max_calls is not None:
        total = caller_max_calls
    elif ticket_applied:
        total = None
    else:
        total = st.user_max_calls
    changes: Dict[str, Any] = {"calls_total": prior or None}
    if caller_max_calls is not None:
        changes["user_max_calls"] = caller_max_calls
    rd.update_status(**changes)
    return launch(rd, caller_total_max_calls=total, **launch_kwargs)


def cancel(run_id: str, *, store: Optional[str] = None, grace: float = 5.0) -> RunStatus:
    """SIGTERM the run's process group, then SIGKILL what is left after ``grace``.

    The group, not the pid: ``runners._sh`` gives every worker its own session so
    a timeout can kill *its* children, but the run process itself is the parent of
    the agent CLIs it spawns directly, and a cancel that left eight ``claude -p``
    processes running would not be a cancel.
    """
    rd = get(run_id, store=store)
    st = rd.status()
    if st.pid is None or not st.alive():
        if st.state == "running":
            # Clear `pending_calls` with the state: a cancelled run that kept a
            # call in flight would hold a phantom charge against its Ticket
            # forever (#1082).
            st = rd.update_status(state="cancelled", finished=time.time(),
                                  pending_calls=0)
        return st
    pgid = None
    try:
        pgid = os.getpgid(st.pid)
    except (ProcessLookupError, PermissionError, AttributeError):
        pass
    _signal(st.pid, pgid, signal.SIGTERM)
    deadline = time.time() + grace
    while time.time() < deadline and st.alive():
        time.sleep(0.1)
    if st.alive():
        _signal(st.pid, pgid, getattr(signal, "SIGKILL", signal.SIGTERM))
    return rd.update_status(state="cancelled", finished=time.time(),
                            stop_reason="cancelled", pending_calls=0)


def _signal(pid: int, pgid: Optional[int], sig: int) -> None:
    try:
        if pgid is not None and hasattr(os, "killpg"):
            os.killpg(pgid, sig)
        else:
            os.kill(pid, sig)
    except ProcessLookupError:
        pass


# ---------------------------------------------------------------------------
# the body of the detached process
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _plain_cli_warnings() -> Iterator[None]:
    """Print AgentDescent package warnings as one plain line (#414, #654).

    The default format is ``<file>:<line>: Category: <text>`` plus the source
    line that raised it (``return evolve(self.tasks, ...)``), which means
    nothing to a CLI user. Warnings raised from the ``agentdescent`` package
    become ``warning: <text>`` instead. ``EarlyStopWarning`` is suppressed on
    the terminal entirely: it only repeats ``EvolutionResult.error``, which the
    status/summary line already shows (the error remains in ``status.json`` /
    ``result.json``). Library callers of ``evolve()`` that skip this context
    keep the default ``warnings`` format.
    """
    from .evolution import EarlyStopWarning

    previous = warnings.formatwarning

    def _from_package(filename: str) -> bool:
        parts = os.path.normpath(filename).replace("\\", "/").split("/")
        return "agentdescent" in parts

    def fmt(message, category, filename, lineno, line=None):  # type: ignore[no-untyped-def]
        if isinstance(message, EarlyStopWarning) or (
                isinstance(category, type) and issubclass(category, EarlyStopWarning)):
            return ""
        if _from_package(filename):
            return f"warning: {message}\n"
        return previous(message, category, filename, lineno, line)

    warnings.formatwarning = fmt
    try:
        yield
    finally:
        warnings.formatwarning = previous


# Back-compat alias for the #414 name.
_plain_held_out_warning = _plain_cli_warnings


def execute(rd: RunDir, *, budget_usd: Optional[float] = None,
            usd_per_call: Optional[float] = None,
            max_calls: Optional[int] = None,
            max_usd: Optional[float] = None,
            user_max_calls: Optional[int] = None) -> EvolutionResult:
    """Run the spec in ``rd`` **in this process**, keeping the directory current.

    This is what the detached child calls; it is also usable directly for a
    foreground run (``agentdescent evolve`` without ``--detach``). The engine's
    ``on_round`` hook writes ``status.json`` and ``rounds.jsonl``; the ledger
    lives under the run so a later :func:`resume` continues it; the result and
    the materialised tree are written at the end whatever the outcome.

    ``max_calls`` / ``max_usd`` are the run-level caps charged **before** each
    model call (#1166). They are stricter than ``budget_usd``, which is a
    between-round warning plus a ``stop_when``: a four-worker round on
    ``max_calls=1`` still made four calls under that budget, and makes one here.
    A capped run ends ``done`` with ``stop_reason="budget"`` and ``stop_detail``
    naming the limit and the spend.
    """
    from .agents import Usage
    from .evolvespec import EvolveSpec, SpecError, build_call_limit, compose
    from .filetree import materialize

    # Refuse before marking running: a missing usd_per_call must not look like a
    # live run that later "ended without reporting".
    try:
        require_budget_pair(budget_usd, usd_per_call)
        max_calls, operator_bound = _clamped_max_calls(max_calls, rd.run_id)
    except RunStoreError as e:
        rd.update_status(state="failed", finished=time.time(), error=str(e)[:2000])
        raise

    spec = EvolveSpec.from_dict(rd.spec_dict())
    usage = Usage()
    # The run-level cap (#1166). Built here rather than in the engine so a
    # detached child and a foreground run charge the same way; a spec's own
    # `max_calls` / `max_usd` knobs are validated by `compose`.
    try:
        limit = build_call_limit(max_calls=max_calls, max_usd=max_usd,
                                 usd_per_call=usd_per_call)
    except SpecError as e:
        # A bad cap is a refusal, not a live run: record it and never mark
        # running, the same shape as a missing usd_per_call above.
        rd.update_status(state="failed", finished=time.time(), error=str(e)[:2000])
        raise RunStoreError(str(e)) from None
    if limit is not None and operator_bound:
        # So `status` says which ceiling stopped the run, not just "max_calls".
        limit.source = OPERATOR_MAX_CALLS_ENV

    # The caller's own cap, as a total over the run's launches (#1375). A
    # resume hands it to the detached child in a run-scoped marker; a foreground
    # `evolve` names it directly. Earlier launches' calls count against it.
    resume_cap, resume_cap_present = _scoped_marker(RESUME_CALLER_CAP_ENV, rd.run_id)
    caller_total = resume_cap if resume_cap_present else user_max_calls
    # Calls the launches before this one made: the base of `calls_total`.
    launch_base = calls_before_relaunch(rd.status())
    prior = launch_base if resume_cap_present else 0
    if user_max_calls is not None and not resume_cap_present:
        rd.update_status(user_max_calls=int(user_max_calls))

    def _progress() -> None:
        # Mid-call rewrite so CLI/MCP status shows work in flight (#358).
        # Advisory: a write failure must not take the actor down with it.
        # Values are read under the status lock so concurrent callbacks from
        # actor threads store snapshots in order, never an older one last.
        try:
            with rd.status_lock():
                rd.update_status(calls=_shown_calls(),
                                 pending_calls=usage.pending,
                                 phase=usage.phase)
        except Exception:
            pass

    # Earlier launches' calls, shown in `calls` only when they count against
    # the cap this launch enforces (the caller's own total, #1375).
    shown_prior = [0]

    def _shown_calls() -> int:
        return int(usage.calls) + int(shown_prior[0])

    usage.on_change = _progress
    rd.update_status(state="running", pid=os.getpid(), started=time.time(),
                     kind=spec.kind, target=spec.target)
    # A resume relaunches on this run's own directory, so the ledger already
    # holds rows and its panel already holds a best reward. Both are read here,
    # before the run starts, or the second pass renumbers from zero and reports
    # a best that is only its own (#1092).
    previous = rd.rounds()
    best: List[float] = [r for r in
                         (_finite_or_none(row.get("held_out_reward"))
                          for row in previous) if r is not None]
    # One past the last round on disk; 0 for a run that has not recorded any,
    # which is the fresh-run behaviour.
    round_base = 1 + max((row["round"] for row in previous
                          if isinstance(row.get("round"), int)), default=-1)

    def on_round(info: RoundInfo) -> None:
        rd.append_round(info)
        # Non-finite rewards are a failed measurement, not a score: tracking
        # them makes ``max(best)`` order-dependent (``max([1.0, nan])`` is
        # 1.0 but ``max([nan, 1.0])`` is nan) and poisons status.json for
        # the panel. Budget already skips them (#243); the store must too.
        reward = _finite_or_none(info.held_out_reward)
        if reward is not None:
            best.append(reward)
        with rd.status_lock():
            _store_round(info, reward)

    candidate_round = [0]

    def on_reports(reports: Sequence[Any]) -> None:
        # Keep what the merger measured and rejected, so a run that learned
        # nothing can say *what* it proposed (#452). Same privacy knob as the
        # rollout records: `record_rollouts: false` writes neither file.
        records = candidate_records(reports, candidate_round[0])
        candidate_round[0] += 1
        if records:
            rd.append_candidates(records)

    def _store_round(info: RoundInfo, reward: Optional[float]) -> None:
        changes: Dict[str, Any] = dict(
            round=info.round + 1, last_reward=reward,
            best_reward=max(best) if best else None, calls=_shown_calls(),
            pending_calls=usage.pending, phase=usage.phase)
        st = rd.status()
        # `committed` is per round and accumulates; `rollouts` is already a
        # running total ("Rollouts completed by the end of this round,
        # cumulative" -- RoundInfo), so adding it summed a sum. Measured on a
        # 630-round run: 1,270 calls and a reported 397,530 rollouts, which is
        # 630x631 -- the triangular number, growing quadratically with rounds.
        # A number in `status` is read by a person deciding whether to cancel.
        changes["committed"] = st.committed + info.committed
        if info.propose_errors:
            changes["propose_errors"] = st.propose_errors + info.propose_errors
            if st.propose_error is None:
                changes["propose_error"] = info.propose_error
        changes["rollouts"] = info.rollouts
        # RoundInfo.tokens is the same running-total shape as rollouts; the
        # meter sums prompt + completion, so this is the spend so far.
        changes["tokens"] = info.tokens
        if usd_per_call is not None:
            changes["usd"] = round(usage.calls * usd_per_call, 4)
        rd.update_status(**changes)

    overrides: Dict[str, Any] = {}
    if limit is not None:
        # Wins over a spec's own knobs: an explicit run option is the sharper
        # instruction, exactly as every other override works (#1166).
        overrides["call_limit"] = limit
    if budget_usd is not None:
        def stop_when(info: RoundInfo) -> bool:
            # Asked between rounds, where max_calls is; the run overshoots by at
            # most one round and reports the spend it actually incurred.
            return usage.calls * usd_per_call >= budget_usd

        overrides["stop_when"] = stop_when
    # Keep the rollouts so `show` can say why the reward is what it is (#452).
    # The engine's own store lands under the ledger (`ledger/trajectories/`,
    # outside the ledger's git index). A spec that already chose where (or
    # whether) to record in its `evolve` block keeps that choice.
    if (spec.record_rollouts and "record_trajectories" not in spec.evolve
            and "trajectory_store" not in spec.evolve and spec.kind != "policy_slot"):
        overrides["record_trajectories"] = True
    if spec.record_rollouts and spec.kind != "policy_slot":
        # `show` reads the merger's rejected candidates back from this (#452).
        overrides["on_reports"] = on_reports
    # Continue the ledger's numbering. The file is the record, so its floor wins
    # over a spec that names a smaller base; the engine still takes the further
    # of this and a restored checkpoint.
    overrides["round_base"] = round_base
    try:
        comp = compose(spec, usage=usage, on_round=on_round, repo_path=rd.ledger_path,
                       **overrides)
        # The cap this run really enforces -- the run option, or the one
        # `compose` built from the spec's knobs (#1166) -- onto the live line
        # before the first call (#1249). A dollar-only cap has no call number,
        # so it writes no denominator.
        cap = limit if limit is not None else getattr(comp, "call_limit", None)
        if caller_total is not None:
            # The caller's cap is a total for the run (#1375): the calls earlier
            # launches made count against it. Every other cap this launch has
            # -- the run option, a spec knob, the operator ceiling, a Ticket's
            # number -- is a per-launch allowance, because this child's meter
            # starts at 0. So the enforced total is the lower of the caller's
            # total and (earlier calls + this launch's allowance).
            from .budget import CallLimit

            enforced_total = int(caller_total)
            if cap is not None and cap.max_calls is not None:
                enforced_total = min(enforced_total,
                                     prior + int(cap.max_calls))
            if cap is None or cap is not limit:
                cap = CallLimit(max_calls=enforced_total,
                                max_usd=None if cap is None else cap.max_usd,
                                usd_per_call=(usd_per_call if cap is None
                                              else cap.usd_per_call))
                comp.kwargs["call_limit"] = cap
            else:
                cap.max_calls = enforced_total
            cap.prior_calls = prior
            shown_prior[0] = prior
        rd.update_status(rounds=comp.kwargs.get("rounds"), notes=comp.notes,
                         calls=_shown_calls(),
                         usd=None if usd_per_call is None else 0.0,
                         calls_cap=(None if cap is None else cap.max_calls))
        with _plain_cli_warnings():
            result = comp.run()
    except BaseException as e:  # noqa: BLE001 - the child must report before dying
        rd.update_status(state="failed", finished=time.time(),
                         pending_calls=0, phase=None,
                         error=f"{type(e).__name__}: {e}"[:2000])
        raise
    result.save(rd.result_path)
    if comp.tree is not None:
        shutil.rmtree(rd.tree_path, ignore_errors=True)
        materialize(result.state, rd.tree_path)
    final = _finite_or_none(result.final_reward)
    initial = _finite_or_none(getattr(result, "initial_reward", None))
    # Which limit fired, from whichever cap this run actually had: the run
    # option, or the one `compose` built from the spec's knobs (#1166). `cap`
    # is the same object the live write above put on the line (#1249).
    detail = cap.detail() if cap is not None else None
    stop_reason = result.stop_reason
    if (detail is None and cap is not None and cap.prior_calls
            and cap.max_calls is not None
            and cap.prior_calls >= cap.max_calls and not result.error):
        # A resume whose caller cap earlier launches already spent (#1375):
        # no call was even tried, so nothing recorded a BudgetStop, but the
        # run stopped on that cap and has to say so.
        detail = cap.spent_detail()
        stop_reason = "budget"
    rd.update_status(
        state="failed" if result.error else "done", finished=time.time(),
        stop_reason=stop_reason, stop_detail=detail, error=result.error,
        best_reward=max(best) if best else final,
        last_reward=final, initial_reward=initial,
        test_reward=_finite_or_none(getattr(result, "test_reward", None)),
        calls=_shown_calls(), pending_calls=0, phase=None,
        calls_total=(launch_base + int(usage.calls)) or None,
        usd=None if usd_per_call is None else round(usage.calls * usd_per_call, 4))
    return result


# ---------------------------------------------------------------------------
# A read-only view over HTTP, for a host's UI to embed
# ---------------------------------------------------------------------------

#: Where ``agentdescent serve`` listens. Loopback only and read-only: the run
#: store holds a spec, a diff and a reward curve, and anything that can reach
#: this port can already read those files. Nothing here mutates a run -- start,
#: cancel and apply stay on the CLI and the MCP server, where the user is.
DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8787

#: How often ``GET /api/runs/<id>/events`` checks ``rounds.jsonl`` for a new
#: line. The stream is a local read model, not a message bus: polling a small
#: append-only file is cheaper than wiring a thread-safe pub/sub just for this
#: endpoint, and it keeps the server read-only. Tests pass a smaller value.
EVENT_POLL_SECONDS = 0.5

#: How long an idle stream waits before writing a ``: keep-alive`` comment.
#: A module constant rather than a literal so a test can exercise the branch;
#: proxies and browsers otherwise drop a connection that says nothing for a
#: while, and the client would silently stop following a run with long rounds.
EVENT_KEEPALIVE_SECONDS = 15.0


def _run_id_in(rest: str) -> Optional[str]:
    """The run id in the path after ``/api/runs/``, or ``None`` if it is not one.

    A run id indexes a directory under the store, so a separator or a dot entry
    is a traversal attempt. Both endpoints that take an id use this one check so
    the SSE route and the JSON route cannot drift apart.
    """
    if not rest or "/" in rest or rest in (".", ".."):
        return None
    return rest


_PANEL_HTML = """<!doctype html>
<meta charset="utf-8"><title>AgentDescent runs</title>
<style>
 :root { color-scheme: light dark; --fg:#1a1a1a; --dim:#6b7280; --line:#e5e7eb; --ok:#15803d; --bad:#b91c1c; --run:#1d4ed8; }
 @media (prefers-color-scheme: dark) { :root { --fg:#e5e7eb; --dim:#9ca3af; --line:#374151; --ok:#4ade80; --bad:#f87171; --run:#60a5fa; } }
 body { font: 13px/1.5 ui-sans-serif, system-ui, sans-serif; color: var(--fg); margin: 0; padding: 12px; }
 h1 { font-size: 13px; font-weight: 600; margin: 0 0 10px; }
 table { border-collapse: collapse; width: 100%; }
 th { text-align: left; font-weight: 500; color: var(--dim); font-size: 11px; padding: 0 8px 4px 0; }
 td { padding: 5px 8px 5px 0; border-top: 1px solid var(--line); vertical-align: top; }
 .id { font-family: ui-monospace, monospace; font-size: 11px; }
 .target { color: var(--dim); word-break: break-all; }
 .done { color: var(--ok); } .failed, .cancelled { color: var(--bad); } .running { color: var(--run); }
 .num { font-variant-numeric: tabular-nums; }
 .empty { color: var(--dim); }
</style>
<h1>AgentDescent runs <span id="n" class="empty"></span></h1>
<div id="out" class="empty">loading...</div>
<script>
const fmt = (v, d) => (v === null || v === undefined) ? d : v;
async function tick() {
  let runs;
  try { runs = await (await fetch('api/runs', {cache: 'no-store'})).json(); }
  catch (e) { document.getElementById('out').textContent = 'cannot reach the run store'; return; }
  document.getElementById('n').textContent = runs.length ? '(' + runs.length + ')' : '';
  if (!runs.length) { document.getElementById('out').innerHTML = '<p class="empty">No runs yet.</p>'; return; }
  const rows = runs.map(r => {
    const rounds = r.rounds ? (r.round + '/' + r.rounds) : String(r.round);
    const best = r.best_reward === null || r.best_reward === undefined ? '-' : r.best_reward.toFixed(3);
    const usd = r.usd === null || r.usd === undefined ? '' : ' $' + r.usd.toFixed(2);
    return '<tr><td class="id">' + r.run_id + '</td>' +
           '<td class="' + r.state + '">' + r.state + '</td>' +
           '<td class="num">' + rounds + '</td>' +
           '<td class="num">' + best + '</td>' +
           '<td class="num">' + fmt(r.calls, 0) + usd + '</td>' +
           '<td class="target">' + fmt(r.kind, '?') + ': ' + fmt(r.target, '?') + '</td></tr>';
  }).join('');
  document.getElementById('out').innerHTML =
    '<table><tr><th>run</th><th>state</th><th>round</th><th>best</th><th>calls</th><th>target</th></tr>'
    + rows + '</table>';
}
tick(); setInterval(tick, 4000);
</script>
"""


def _is_loopback_origin(origin: str) -> bool:
    """Whether ``origin`` is a page served from this machine's loopback.

    The check is on the *host* of the parsed origin, never a prefix match:
    ``http://127.0.0.1.evil.com`` starts with the right characters and is a
    remote site.
    """
    from urllib.parse import urlparse

    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return (parsed.hostname or "").lower() in ("127.0.0.1", "::1", "localhost")


def _http_handler(store: Optional[str], event_poll: float):
    from http.server import BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        server_version = "agentdescent"

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            # A host's panel runs on another loopback port (dsh web is :3080),
            # so it needs CORS to read the list -- but `*` would let any page
            # the user happens to visit read their run store off localhost.
            # So the Origin is echoed back only when it is itself loopback,
            # which no remote page can claim.
            origin = self.headers.get("Origin")
            if origin and _is_loopback_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: Any) -> None:
            # Sanitize before dump: a NaN in status/rounds would make
            # ``allow_nan=False`` raise, and with ``allow_nan=True`` the
            # browser's JSON.parse would refuse the body.
            body = json.dumps(_sanitize_jsonable(payload), default=str,
                              allow_nan=False).encode()
            self._send(code, body, "application/json")

        def _events(self, run_id: str) -> None:
            """Stream this run's status and new rounds as Server-Sent Events.

            The JSON endpoint answers "what is the state now"; a panel or a
            platform needs "tell me when the next round lands" without polling.
            The stream is read-only and poll-based: ``rounds.jsonl`` is appended
            by the run's own process, so no in-process event bus is needed and
            the server keeps its single read-only boundary.

            Event ids are the 0-based append ordinal in ``rounds.jsonl``, so a
            reconnecting client can send ``Last-Event-ID`` and resume after the
            last event it saw.
            """
            try:
                rd = get(run_id, store=store)
            except RunStoreError as e:
                return self._json(404, {"error": str(e)})

            last_id = -1
            raw_id = self.headers.get("Last-Event-ID")
            if raw_id:
                try:
                    last_id = max(-1, int(raw_id))
                except ValueError:
                    last_id = -1

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.close_connection = True
            # A reverse proxy that buffers would hold every event until the
            # response ends, which for a live run is never.
            self.send_header("X-Accel-Buffering", "no")
            origin = self.headers.get("Origin")
            if origin and _is_loopback_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()

            def emit(event: str, payload: Any,
                     event_id: Optional[int] = None) -> None:
                if event_id is not None:
                    self.wfile.write(f"id: {event_id}\n".encode())
                self.wfile.write(f"event: {event}\n".encode())
                body = json.dumps(_sanitize_jsonable(payload), default=str,
                                  allow_nan=False)
                self.wfile.write(("data: " + body + "\n\n").encode())
                self.wfile.flush()

            try:
                # The client should reconnect after a dropped stream; the
                # event ids make that resume rather than replay.
                self.wfile.write(b"retry: 1000\n\n")
                self.wfile.flush()
                state = rd.status()
                emit("status", state.to_dict())
                last_state = state.state
                last_keepalive = time.monotonic()
                while True:
                    state = rd.status()
                    if state.state != last_state:
                        emit("status", state.to_dict())
                        last_state = state.state
                    for seq, row in enumerate(rd.rounds()):
                        if seq > last_id:
                            emit("round", row, seq)
                            last_id = seq
                    if state.state in ("done", "failed", "cancelled"):
                        self.close_connection = True
                        return
                    if time.monotonic() - last_keepalive >= EVENT_KEEPALIVE_SECONDS:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        last_keepalive = time.monotonic()
                    time.sleep(event_poll)
            except (BrokenPipeError, ConnectionResetError):
                # The panel closed the tab; that is a normal end for a stream.
                return

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler's spelling
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path in ("/", "/index.html"):
                return self._send(200, _PANEL_HTML.encode(), "text/html; charset=utf-8")
            if path == "/api/runs":
                return self._json(200, [s.to_dict() for s in list_runs(store=store)])
            if path.startswith("/api/runs/"):
                rest = path[len("/api/runs/"):]
                if rest.endswith("/events"):
                    run_id = _run_id_in(rest[:-len("/events")])
                    if run_id is None:
                        return self._json(400, {"error": "bad run id"})
                    return self._events(run_id)
                run_id = _run_id_in(rest)
                if run_id is None:
                    return self._json(400, {"error": "bad run id"})
                try:
                    rd = get(run_id, store=store)
                    return self._json(200, {**rd.status().to_dict(), "rounds": rd.rounds()})
                except RunStoreError as e:
                    return self._json(404, {"error": str(e)})
            self._json(404, {"error": "not found"})

        def log_message(self, *args: Any) -> None:
            """Silent: this runs under a host that owns the console."""

    return Handler


def serve_http(*, host: str = DEFAULT_HTTP_HOST, port: int = DEFAULT_HTTP_PORT,
               store: Optional[str] = None, serve_forever: bool = True,
               event_poll: float = EVENT_POLL_SECONDS):
    """Serve the run store read-only on loopback, for a host UI to embed.

    ``GET /`` is a small self-refreshing page, ``GET /api/runs`` the list,
    ``GET /api/runs/<id>`` one run with its rounds, and
    ``GET /api/runs/<id>/events`` a Server-Sent Events stream of status changes
    and new rounds. Returns the server so a caller (a test) can drive it; with
    ``serve_forever`` it blocks.

    ``event_poll`` is how often the stream checks ``rounds.jsonl``; it is a
    wall-clock knob for a local read model, not a result knob.
    """
    from http.server import ThreadingHTTPServer

    if event_poll <= 0:
        raise ValueError("event_poll must be positive")
    httpd = ThreadingHTTPServer((host, port), _http_handler(store, event_poll))
    if serve_forever:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
    return httpd
