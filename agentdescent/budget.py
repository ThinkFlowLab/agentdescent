"""Budget governor: graceful degradation before the hard token stop.

``max_tokens`` is a brake: when the spend reaches it the run stops, full stop.
A brake is the floor of cost control, not its ceiling. The last 10% of a token
budget is the most expensive part of the run to waste — the search has already
paid for its exploration, and a round dispatched there may never finish. What a
cost-aware search does instead, and what this module provides, is **degrade
before the wall**:

* at ``soft_floor`` (default 75%) of the budget, stop building fusion
  tournaments. The tournament is an extra held-out sweep of the surviving
  candidates and their fused candidate — pure ranking spend, and the ranking
  can survive without it for the last few rounds;
* at ``hard_floor`` (default 90%), stop the self-verify rollout. That rollout
  doubles the cost of every proposal for a delta the acceptance test folds in
  as a *tie-breaker weight* (``observe_delta`` with a weight of ``min(1,
  4*|delta|)``); skipping it costs ranking precision on the advantage signal
  and nothing on the commit gates, which read the full held-out set either way;
* the **projection** tells the round barrier whether the *next* round fits the
  remaining budget, so a run that cannot afford round N+1 ends at N with a
  clean merge instead of being cut mid-round at the wall.

The three thresholds are one design: every stage of a merge that is optional
ranking spend degrades before anything that decides a commit degrades, and
nothing that decides a commit ever degrades. The gate, the conflict resolution
and the Beta-posterior acceptance run to the last round exactly as they ran in
the first.

All of this is inert without ``max_tokens``: no budget, no governor, no change
to the run. With a budget, the governor changes *how* the tail of the run is
spent, never whether the run's numbers mean anything.
"""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TYPE_CHECKING

if TYPE_CHECKING:  # annotations only: no runtime import, no cycle risk
    from .agents import Completion


#: Where the fusion tournament stops being built: 75% of the budget spent.
#: The tournament is the most expensive piece of optional ranking (a held-out
#: sweep of every survivor plus the fusion), and it is the piece whose absence
#: costs the least: candidates still commit through the same acceptance gate.
SOFT_FLOOR = 0.75

#: Where the self-verify rollout stops: 90% of the budget spent. This is the
#: last thing to go because it is the cheapest of the optional spends and the
#: one closest to the merge: its delta feeds the acceptance test's
#: ``observe_delta`` tie-breaker. Skipping it at 90% trades that tie-breaker
#: for the run actually finishing its round.
HARD_FLOOR = 0.90


class BudgetStop(Exception):
    """A model call that a run-level call budget refused to make (#1166).

    Raised by :meth:`CallLimit.reserve` **before** the call, and caught by name
    in :mod:`agentdescent.evolution` -- the worker wrapper's generic
    ``except Exception`` would otherwise record a clean budget stop as a failed
    worker, and the run would end ``failed`` with an error instead of a named
    stop.
    """

    def __init__(self, limit: str, observed: float, cap: float,
                 source: Optional[str] = None) -> None:
        self.limit = limit
        self.observed = observed
        self.cap = cap
        #: The knob that set the cap, when it is worth naming in ``status``
        #: (the operator's environment ceiling, #1082); ``None`` for a flag.
        self.source = source
        super().__init__(f"{limit}={cap} reached")

    def detail(self) -> str:
        """One line for ``status``: which limit fired and what was spent."""
        name = f"{self.limit} ({self.source})" if self.source else self.limit
        if self.limit == "max_calls":
            return (f"{name}: {int(self.observed)} call(s) made, "
                    f"cap {int(self.cap)}")
        return f"{name}: ${self.observed:.4f} spent, cap ${self.cap:.4f}"


@dataclass
class CallLimit:
    """A run-level cap on calls and dollars, charged before every call (#1166).

    ``reserve()`` *is* the mechanism: it runs before the call is made, so "the
    call did not happen" is structural rather than a check after the fact. The
    engine's round-barrier ``max_calls`` is a different quantity -- it bounds
    where to stop, so a four-worker round on ``max_calls=1`` still makes four
    calls; this one bounds the calls themselves.

    Thread-safe: ``metrics.measured`` wraps both worker threads and the
    evaluation pool. ``0`` is a limit ("no calls"), not an absence.
    """

    max_calls: Optional[int] = None
    #: A dollar cap needs a per-call price; without one it cannot be charged and
    #: :func:`agentdescent.runstore.require_budget_pair` refuses the run.
    max_usd: Optional[float] = None
    usd_per_call: Optional[float] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False,
                                 compare=False)
    _taken: int = field(default=0, init=False, repr=False, compare=False)
    #: Calls earlier launches of the same run already made, which count against
    #: ``max_calls`` when the cap is the caller's own total for the run (#1375).
    #: 0 for a fresh run, and for a cap the operator ceiling or a Ticket chose.
    prior_calls: int = 0
    #: Names the knob in the refusal when it is not the caller's flag (#1082).
    source: Optional[str] = None
    _stopped: Optional[BudgetStop] = field(default=None, init=False,
                                           repr=False, compare=False)

    def reserve(self) -> None:
        """Take the next call's slot, or raise :class:`BudgetStop`.

        The slot is taken **before** the call so concurrent workers cannot both
        pass a check that only one of them can afford.
        """
        with self._lock:
            n = self._taken + 1
            stop: Optional[BudgetStop] = None
            if self.max_calls is not None and n + self.prior_calls > self.max_calls:
                stop = BudgetStop("max_calls", self._taken + self.prior_calls,
                                  self.max_calls, self.source)
            elif self.max_usd is not None and self.usd_per_call:
                # Tolerance: 3 x 0.01 must not exceed 0.03 through float noise.
                if n * self.usd_per_call > self.max_usd + 1e-9:
                    # No ``source``: a dollar cap has no operator ceiling behind
                    # it (an un-priced one is refused before the run starts).
                    stop = BudgetStop("max_usd", self._taken * self.usd_per_call,
                                      self.max_usd)
            if stop is not None:
                if self._stopped is None:
                    self._stopped = stop
                raise stop
            self._taken = n

    @property
    def stop(self) -> Optional[BudgetStop]:
        """The refusal this limit already made, or ``None`` (#1166).

        The refusal is raised inside a worker and caught somewhere else, so the
        object recorded here is what a later handler re-raises: the numbers
        survive the trip instead of being rebuilt from a message.
        """
        return self._stopped

    @property
    def calls(self) -> int:
        """Calls this limit has admitted so far."""
        return self._taken

    def detail(self) -> Optional[str]:
        """Why the limit refused, or ``None`` when it never did."""
        return None if self._stopped is None else self._stopped.detail()

    def spent_detail(self) -> Optional[str]:
        """The call cap and what the run spent against it, refused or not (#1375).

        A resume whose caller cap is already spent stops before its first
        call, so nothing raised ``BudgetStop`` in that child; the status still
        has to say the cap is spent.
        """
        if self._stopped is not None:
            return self._stopped.detail()
        if self.max_calls is None or not self.prior_calls:
            return None
        return BudgetStop("max_calls", self.prior_calls + self._taken,
                          self.max_calls, self.source).detail()


@dataclass
class BudgetGovernor:
    """Tracks token spend against a cap and decides what to degrade.

    Constructed once per run (or not at all, when ``max_tokens`` is ``None``),
    read at the points where optional spend is about to happen. All reads are
    from the merger's thread or between rounds — the same single-threaded
    contract the round barrier already has — so no lock is needed.

    ``spend`` is called by the engine with the meter's cumulative
    ``prompt_tokens + completion_tokens`` once per round, before the barrier
    checks; ``affords`` answers for the *next* round using the per-round
    average of everything seen so far.
    """

    #: The hard cap, in tokens. ``None`` disables the governor entirely —
    #: every method returns the "no budget" answer, which is the run's
    #: behaviour without this class at all.
    max_tokens: Optional[int] = None
    #: Fraction of the budget at which fusion tournaments stop (see SOFT_FLOOR).
    soft_floor: float = SOFT_FLOOR
    #: Fraction of the budget at which self-verify stops (see HARD_FLOOR).
    hard_floor: float = HARD_FLOOR
    #: Stop when the run's *measured* return per token has fallen off its own
    #: peak by more than :attr:`efficiency_floor`. Off by default: it is an
    #: economic rule, not a safety one, and a run whose reward only ever rises
    #: late would be cut short by it. Turn it on to spend a budget by value
    #: rather than by exhaustion -- it is what lets a run finish *under* its
    #: budget when the search has stopped paying for itself.
    stop_on_diminishing: bool = False
    #: How far below the run's own peak efficiency counts as diminishing. The
    #: default ``0.25`` means "the last rounds returned less than a quarter of
    #: the best rate this run ever achieved". Self-calibrating: it compares the
    #: run against itself, so there is no magic absolute rate to set (a reward
    #: is in ``[0, 1]`` and a token count is in the millions; their ratio has no
    #: interpretable scale, which is exactly why an absolute floor would be a
    #: guess).
    efficiency_floor: float = 0.25
    #: How many efficiency samples before the rule may fire. Four rounds is the
    #: floor at which "the peak" and "the recent rate" are different claims.
    min_efficiency_samples: int = 4
    #: Optional per-candidate value allocator (see :mod:`agentdescent.allocator`).
    #: ``None`` (the default) is the old behaviour exactly: fusion and
    #: self-verify degrade against the global ``soft_floor`` / ``hard_floor``
    #: thresholds, every candidate treated alike. With one, the governor asks it
    #: whether a candidate is worth the expensive spend once the budget is
    #: tight, and feeds the commit outcome back so it learns. The thresholds
    #: remain as the *ceiling* the allocator may never exceed -- the allocator
    #: can skip a candidate the clock would have deep-evaluated, never the
    #: reverse.
    allocator: Optional[Any] = None
    #: Cumulative spend, set by ``spend``. Kept as a field so ``affords`` can
    #: be asked without re-passing the number the caller just passed.
    _spent: int = 0
    #: Per-round deltas of the spend, for the projection in ``affords``.
    _round_deltas: list = field(default_factory=list)
    #: The spend at the last ``spend`` call, so a delta can be computed without
    #: the caller tracking the previous value.
    _last: int = 0
    #: Return-per-token for each completed round, from ``observe``.
    _efficiencies: list = field(default_factory=list)
    #: The previous round's reward and spend, so ``observe`` can difference.
    _prev_reward: Optional[float] = None
    _prev_spent: int = 0

    # -- what the engine reports --------------------------------------------

    def spend(self, tokens: int) -> None:
        """Record the cumulative token spend as of this round's barrier.

        Called once per round, before the budget checks; the deltas between
        calls are what ``affords`` projects on. A first call with ``0`` (a run
        whose meter reports no tokens) is fine and leaves the projection
        uninformative rather than wrong.
        """
        self._round_deltas.append(max(0, tokens - self._last))
        self._last = self._spent = tokens

    # -- what the engine asks ------------------------------------------------

    @property
    def active(self) -> bool:
        """Whether the governor has anything to say (a budget was set)."""
        return self.max_tokens is not None

    def _remaining(self) -> Optional[float]:
        if self.max_tokens is None:
            return None
        return self.max_tokens - self._spent

    def over_budget(self) -> bool:
        """The hard stop: the spend has reached the cap."""
        if self.max_tokens is None:
            return False
        return self._spent >= self.max_tokens

    def allow_fusion_tournament(self) -> bool:
        """Whether the extra held-out sweep of a tournament is affordable.

        The first thing to degrade: ranking precision, not a commit gate.
        """
        if self.max_tokens is None:
            return True
        return self._spent < self.max_tokens * self.soft_floor

    def allow_self_verify(self) -> bool:
        """Whether the double-cost verification rollout is affordable.

        The last thing to degrade: its delta feeds the acceptance test's
        tie-breaker, so it survives the soft floor and only dies at the hard
        one.
        """
        if self.max_tokens is None:
            return True
        return self._spent < self.max_tokens * self.hard_floor

    # -- value-directed allocation (EvoAlloc-style, off by default) ----------

    def candidate_worth(self, ctx: Any) -> bool:
        """Whether ``ctx``'s candidate is worth the expensive evaluation.

        With no :attr:`allocator` this is :meth:`allow_self_verify` -- the old
        behaviour, exactly. With one, and once the budget is tight
        (:attr:`remaining_fraction` below the allocator's ``budget_start``),
        the allocator decides: a candidate it expects to commit keeps the
        spend, one it expects to be rejected loses it. The clock thresholds
        remain the *ceiling*: the allocator can skip a candidate the clock
        would have spent on, never spend on one the clock refused.

        ``ctx`` is whatever the allocator's ``decide`` takes -- the engine
        builds an :class:`~agentdescent.allocator.AllocatorContext` at the call
        site.
        """
        if self.max_tokens is None:
            return True
        if self.allocator is None:
            return self.allow_self_verify()
        decide = getattr(self.allocator, "decide", None)
        if not callable(decide):
            return self.allow_self_verify()
        # The clock's ceiling still applies: no allocator may spend past the
        # hard floor, whatever value it predicts.
        if self._spent >= self.max_tokens * self.hard_floor:
            return False
        remaining = self.remaining_fraction()
        budget_start = getattr(self.allocator, "budget_start", 0.5)
        if remaining >= budget_start:
            return True
        return bool(decide(ctx).deep_eval)

    def observe_allocated(self, ctx: Any, committed: bool) -> None:
        """Feed a merge outcome back to the allocator.

        Called by the engine for every candidate that was actually evaluated,
        so the value model learns which features predict a commit. No-op with
        no allocator."""
        observe = getattr(self.allocator, "observe", None)
        if callable(observe):
            observe(ctx, committed)

    def affords_next_round(self) -> bool:
        """Whether the projection says one more round fits the budget.

        Projects the *average* per-round spend of the rounds seen so far. A
        run with no history (nothing spent yet) always affords a round — a
        budget that cannot afford round one is a ``ValueError`` the caller
        should have raised, not a silent no-op — and a run whose meter reports
        no tokens (``_spent == 0`` after a round) also always affords, because
        the projection has nothing to project with and the token brake will
        never fire anyway.
        """
        if self.max_tokens is None:
            return True
        remaining = self._remaining()
        if remaining <= 0:
            return False
        if not self._round_deltas or self._spent == 0:
            return True
        avg = sum(self._round_deltas) / len(self._round_deltas)
        if avg <= 0:
            return True
        return remaining >= avg

    def remaining_fraction(self) -> float:
        """Fraction of the token budget still unspent, in ``[0, 1]``.

        What a budget-aware :class:`~agentdescent.selection.SelectionPolicy`
        anneals its exploration on. ``1.0`` when no budget was set -- a run
        without a ceiling never runs short of one -- and clamped to ``[0, 1]``
        so an overshoot (the barrier's up-to-one-round lag) reads as "nothing
        left" rather than a negative fraction that would invert the sign of an
        exploration term.
        """
        if self.max_tokens is None or self.max_tokens <= 0:
            return 1.0
        return max(0.0, min(1.0, (self.max_tokens - self._spent) / self.max_tokens))

    def observe(self, reward: Optional[float]) -> None:
        """Record the reward of the round that just finished.

        Called at the top of each round, after :meth:`spend`, with the reward
        the previous round produced (``None`` on the first round, and on a round
        whose measurement failed). The efficiency it records is that round's
        ``Δreward / Δtokens`` -- the run's own return per token, which
        :meth:`diminishing_returns` compares against its own peak.

        A round that spent no tokens records nothing: ``Δreward / 0`` is not
        infinity, it is a round whose cost was not measured, and letting it into
        the sample would make an unmeasured run look infinitely efficient.

        A non-finite reward (``NaN`` or ``inf``) is a failed measurement too, and
        is skipped exactly like ``None``: the next finite round is differenced
        against the last finite one. Letting it through would poison the peak
        -- a leading ``NaN`` peak disables the stop for the rest of the run, an
        ``inf`` one fires it on a run that is still paying for itself.
        """
        if reward is None or not isinstance(reward, (int, float)):
            return
        reward = float(reward)
        if not math.isfinite(reward):
            return
        if self._prev_reward is None:
            self._prev_reward = reward
            self._prev_spent = self._spent
            return
        dtokens = self._spent - self._prev_spent
        dreward = reward - self._prev_reward
        self._prev_reward = reward
        self._prev_spent = self._spent
        if dtokens > 0:
            self._efficiencies.append(dreward / dtokens)

    def diminishing_returns(self) -> bool:
        """Whether the run's return per token has fallen off its own peak.

        The economic stop: keep buying compute while it is still paying, stop
        when it is not -- *even with budget left*, which is the whole point.
        ``max_tokens`` is a ceiling; this is the rule that decides not to spend
        the ceiling.

        Returns ``False`` unless ``stop_on_diminishing`` is set, a budget is in
        force (efficiency needs a token count) and at least
        ``min_efficiency_samples`` rounds have been observed. It also returns
        ``False`` when the run's peak efficiency is not positive: a run that
        never improved has nothing to have declined *from*, and the patience
        counter -- not this -- is the rule for "it never got better".
        """
        if not self.stop_on_diminishing or self.max_tokens is None:
            return False
        samples = self._efficiencies
        # `not samples` as well as the threshold: `min_efficiency_samples <= 0`
        # must not reach `max([])`.
        if not samples or len(samples) < self.min_efficiency_samples:
            return False
        peak = max(samples)
        if peak <= 0:
            return False
        # The recent rate is the mean of the last (up to) two samples, divided
        # by how many there actually are -- with one sample, a fixed `/ 2`
        # reads a run at its own peak as having halved.
        window = samples[-2:]
        recent = sum(window) / len(window)
        return recent < self.efficiency_floor * peak

    # -- what the run reports --------------------------------------------------

    def summary(self) -> dict:
        """The governor's state, for the result and the status line.

        Always a dict (possibly all-``None``), so a caller does not have to
        feature-detect — an inactive governor reports ``None`` fields, which
        is the honest answer to "how much of the budget is left" when there
        is no budget.
        """
        if self.max_tokens is None:
            return {"max_tokens": None, "spent": self._spent,
                    "remaining": None, "fusion_degraded": False,
                    "self_verify_degraded": False}
        return {
            "max_tokens": self.max_tokens,
            "spent": self._spent,
            "remaining": max(0, self.max_tokens - self._spent),
            "fusion_degraded": not self.allow_fusion_tournament(),
            "self_verify_degraded": not self.allow_self_verify(),
        }


# ---------------------------------------------------------------------------
# Adaptive per-call thinking budget (o1-style test-time scaling)
# ---------------------------------------------------------------------------


@dataclass
class CallBudget:
    """A mutable per-call max_tokens, set by the engine before each expansion.

    The engine's :class:`BudgetGovernor` decides how many tokens the *next*
    model call should be allowed to spend, and writes that number here. A
    :func:`budgeted_completion` wrapper reads it and delegates to the underlying
    adapter with the right ``max_tokens``.

    The o1 insight, applied to search: a reasoning model's per-call thinking
    budget should be **proportional to the expected value of that expansion** —
    a promising, under-explored parent deserves more room to think than a
    dead-end one the search has already tried five times. The engine knows the
    parent's score and the remaining budget; the adapter knows how to call the
    model; this object is the one place they meet.

    ``base`` is the default the adapter was constructed with. The engine never
    raises ``next`` above ``base`` (a model call that costs more than the
    caller's configured ceiling is a bill the caller did not agree to), and
    never drops it below ``floor`` — by default ``max(256, base // 4)``
    capped at ``base`` (a reasoning model starved below a quarter of its
    budget returns empty content — measured, see
    :func:`agentdescent.agents.claude`).
    """

    #: The adapter's configured max_tokens — the ceiling the engine never
    #: exceeds.
    base: int = 4096
    #: What the next call should use. Set by the engine before each expansion;
    #: ``None`` means "use ``base``" (the adapter's own default), which is the
    #: state a run without adaptive budgeting stays in.
    next: Optional[int] = None
    #: The floor: a reasoning model below this returns nothing. Measured on
    #: deepseek-v4-flash at 1024: four of eight reflection prompts came back
    #: empty. The default is ``max(256, base // 4)``, **capped at** ``base`` so
    #: a small configured ceiling (``base < 256``) cannot be silently raised
    #: above what the caller agreed to (#234).
    floor: Optional[int] = None

    def __post_init__(self) -> None:
        if self.base < 1:
            raise ValueError(f"base must be >= 1, got {self.base}")
        if self.floor is None:
            # Cap at base: an absolute 256 floor above a smaller configured
            # ceiling would make every allocate() overspend (#234).
            self.floor = min(self.base, max(256, self.base // 4))
        elif self.floor < 1:
            raise ValueError(f"floor must be >= 1, got {self.floor}")
        elif self.floor > self.base:
            raise ValueError(
                f"floor ({self.floor}) cannot exceed base ({self.base})")

    def allocate(self, score: float, budget_remaining: float,
                 *, max_boost: float = 1.0) -> None:
        """Set ``next`` for the upcoming expansion.

        The allocation is a product of two factors:

        * **Score factor** (``0.5 + 0.5 * score``): a high-scoring parent
          gets the full ``base``; a zero-scoring one gets half. The parent's
          score is the search's own estimate of how promising it is, so this
          is "spend more thinking where the search says it is worth it."

        * **Budget factor** (``0.5 + 0.5 * budget_remaining``): early in the
          run, when there is budget to exploit what exploration finds, the
          engine allows full thinking; late, when there is not, it tightens.
          This is the same annealing :class:`CostEfficient` uses on the
          exploration bonus, applied to the thinking budget — both are "spend
          more while you still have time to act on it."

        The product ranges from ``base * 0.25`` (dead-end parent, no budget
        left) to ``base`` (promising parent, full budget), never above ``base``
        and never below ``floor``. ``max_boost`` > 1 is allowed but only when
        the caller explicitly sets it — a budget that lets the engine raise
        the per-call ceiling above the adapter's configured ``max_tokens`` is
        a bill the caller has to opt into.
        """
        s = 0.5 + 0.5 * max(0.0, min(1.0, float(score)))
        b = 0.5 + 0.5 * max(0.0, min(1.0, float(budget_remaining)))
        ceiling = int(self.base * max_boost)
        self.next = max(self.floor, min(ceiling, int(self.base * s * b)))


def budgeted_completion(
    factory: Callable[[int], "Completion"],
    budget: CallBudget,
) -> "Completion":
    """Wrap a ``max_tokens -> Completion`` factory into an adaptive Completion.

    The factory is called once per distinct ``max_tokens`` value (cached), so
    a run that stays at the default pays one construction and a run that
    adapts pays one per step it adapts to — not one per call.

    Usage::

        from agentdescent.budget import CallBudget, budgeted_completion
        from agentdescent.agents import claude, LLMAgent

        budget = CallBudget(base=8192)
        agent = LLMAgent(budgeted_completion(
            lambda mt: claude(model="claude-sonnet-4-5", max_tokens=mt, usage=u),
            budget))

        evolve(tasks, reward, agent=agent, max_tokens=500_000,
               call_budget=budget, usage=u)

    Without ``call_budget`` the engine never touches ``budget.next`` and the
    factory is called once with ``budget.base`` — the same cost as constructing
    ``claude(max_tokens=8192)`` directly.
    """

    cache: dict[int, "Completion"] = {}

    def complete(prompt: str) -> str:
        mt = budget.next if budget.next is not None else budget.base
        if mt not in cache:
            cache[mt] = factory(mt)
        return cache[mt](prompt)

    return complete
