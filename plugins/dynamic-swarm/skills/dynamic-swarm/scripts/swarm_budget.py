"""Estimate and reserve a batch of independent Codex assignments. Python 3.9+.

Pass only settled work in spent.tokens and spent.usd. Include every admitted
assignment (pending or running) in active, and count each admission once in
spent.started. Preserve the returned reservation. Set its confirmed_at UTC
timestamp when the native worker successfully starts. The
controller owns atomic admission, settlement and changes to the task graph.
"""

from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
import math


# Local planning assumptions, in input and output tokens before per-call overhead.
WORK_ESTIMATES = {1: (500, 200), 2: (1000, 450), 3: (1800, 800),
                  4: (3200, 1400), 5: (5000, 2200)}
DEFAULTS = {
    "max_agents": None,
    "host_max_agents": None,
    "max_depth": 2,
    "max_starts": None,
    "min_complexity": 1,
    "token_budget": None,
    "reserve_tokens": 2400,
    "input_overhead": 250,
    "output_overhead": 80,
    "usd_budget": None,
    "reserve_usd": 0,
    "input_usd_per_million": None,
    "output_usd_per_million": None,
    "usage": None,
    "usage_ttl_seconds": 300,
}


def integer(value, name, minimum=0):
    if type(value) is not int or (minimum is not None and value < minimum):
        raise ValueError(f"Invalid integer for {name}: {value!r}")
    return value


def amount(value, name):
    if type(value) not in (float, int) or value < 0 or (
        type(value) is float and not math.isfinite(value)
    ):
        raise ValueError(f"{name} must be a finite nonnegative number")
    return Decimal(str(value))


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def usage_capacity(config, active, workers, now):
    """Return available seats, or None if neither seat count nor cap is known."""
    usage = {} if config["usage"] is None else config["usage"]
    if not isinstance(usage, dict):
        raise ValueError("usage must be a snapshot object")
    ttl = integer(config["usage_ttl_seconds"], "usage_ttl_seconds")
    sampled = timestamp(usage.get("as_of"))
    slots = usage.get("available_slots")
    pct = usage.get("remaining_pct")
    readings = []
    if slots is not None:
        slots = integer(slots, "available_slots")
        slots_at = timestamp(usage.get("slots_as_of", usage.get("as_of")))
        readings.append(slots_at)
    if pct is not None:
        pct = amount(pct, "remaining_pct")
        if pct > 100:
            raise ValueError("remaining_pct must be between 0 and 100")
        readings.append(sampled)
    if not readings or any(t is None or t > now for t in readings):
        state = "unknown"
    elif (now - min(readings)).total_seconds() > ttl:
        state = "stale"
    else:
        state = "fresh"

    # A positive quota is not a concurrency limit. A reported zero is a stop
    # even when its timestamp is missing or stale.
    if slots == 0 or pct == 0:
        return 0, state, "usage snapshot reports zero availability"
    free = None if workers is None else max(0, workers - len(active))
    if slots is not None:
        # Snapshot slots are *additional* openings at measurement time. A worker
        # confirmed before then is already accounted for in the slot reading.
        # A queued reservation can predate the reading without occupying a
        # native slot, so the time of confirmed launch matters here.
        claimed = 0
        for reservation in active:
            confirmed = timestamp(reservation.get("confirmed_at"))
            if slots_at is None or slots_at > now or confirmed is None or confirmed >= slots_at:
                claimed += 1
        remaining = max(0, slots - claimed)
        free = remaining if free is None else min(free, remaining)
    return free, state, "usage or concurrent-worker capacity"


def task_id(item):
    key = item.get("id")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Every task or reservation requires a nonempty string id")
    return key


def ids(values, name):
    if not isinstance(values, (list, tuple, set)) or any(
        not isinstance(value, str) or not value.strip() for value in values
    ):
        raise ValueError(f"{name} must contain task identifiers")
    return set(values)


def priced_usd(incoming, outgoing, input_price, output_price):
    """Decimal USD for token counts at explicit USD-per-million prices."""
    tokens_in = integer(incoming, "input_tokens")
    tokens_out = integer(outgoing, "output_tokens")
    rate_in = amount(input_price, "input_usd_per_million")
    rate_out = amount(output_price, "output_usd_per_million")
    price = (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000
    return price.quantize(Decimal("0.000000001"), rounding=ROUND_CEILING)


def plan(config, tasks, active, spent):
    """Select a feasible subset in priority order. All returned values are JSON-safe.

    Candidate fields: id, complexity (1..5), depth (1 for a direct worker),
    priority (larger first), depends_on (task ids), parallelizable (boolean),
    and optional input_tokens / output_tokens before coordination overhead.
    The caller derives depth and readiness from its recorded run state.
    """
    config = {**DEFAULTS, **config}
    now = datetime.now(timezone.utc)
    reserved = {task_id(item) for item in active}
    candidates = [task_id(item) for item in tasks]
    if len(reserved) != len(active) or len(set(candidates)) != len(candidates):
        raise ValueError("Task ids must be unique within each input collection")
    done = ids(spent.get("done", []), "done")
    if reserved & done:
        raise ValueError("A task cannot be both settled and active")

    # Both limits include the coordinator. Neither overrides the other.
    caps = [integer(config[k], k, 1) for k in ("max_agents", "host_max_agents")
            if config[k] is not None]
    workers = min(caps) - 1 if caps else None
    max_depth = integer(config["max_depth"], "max_depth")
    max_starts = config["max_starts"]
    if max_starts is not None:
        integer(max_starts, "max_starts")
    min_complexity = integer(config["min_complexity"], "min_complexity", 1)
    if min_complexity > 5:
        raise ValueError("min_complexity exceeds the 1..5 complexity scale")
    paid = integer(spent.get("tokens", 0), "spent.tokens")
    starts = max(len(active), integer(spent.get("started", len(active)), "spent.started"))
    held = sum(integer(item["tokens"], "reservation.tokens") for item in active)
    reserve = integer(config["reserve_tokens"], "reserve_tokens")
    free_tokens = None
    if config["token_budget"] is not None:
        budget = integer(config["token_budget"], "token_budget")
        free_tokens = max(0, budget - reserve - paid - held)
    input_overhead = integer(config["input_overhead"], "input_overhead")
    output_overhead = integer(config["output_overhead"], "output_overhead")
    input_price = config["input_usd_per_million"]
    output_price = config["output_usd_per_million"]
    if (input_price is None) != (output_price is None):
        raise ValueError("Supply both input and output prices together")
    if input_price is not None:
        amount(input_price, "input_usd_per_million")
        amount(output_price, "output_usd_per_million")
    keep = amount(config["reserve_usd"], "reserve_usd")

    free_usd = None
    cost_error = None
    if config.get("usd_budget") is not None:
        dollars = amount(config["usd_budget"], "usd_budget")
        settled = spent.get("usd", None if paid else 0)
        if input_price is None:
            cost_error = "dollar budget requires input and output prices"
        elif not spent.get("coordinator_usd_known", True):
            cost_error = "report cumulative coordinator cost with root-usage TOKENS --usd USD"
        elif settled is None or any(item.get("usd") is None for item in active):
            cost_error = "dollar budget requires pricing for settled and reserved work"
        else:
            committed = sum(amount(item["usd"], "reservation.usd") for item in active)
            free_usd = max(Decimal(0), dollars - keep - amount(settled, "spent.usd") - committed)

    free_slots, usage_state, capacity_reason = usage_capacity(config, active, workers, now)
    if free_slots is None:
        # No host measurement or configured cap. Plan only the finite queue.
        free_slots = len(candidates)
    starts_remaining = None if max_starts is None else max(0, max_starts - starts)
    limits = {
        "usage_state": usage_state, "free_slots": free_slots, "active_workers": len(active),
        "starts_remaining": starts_remaining, "token_headroom": free_tokens,
        "usd_headroom": float(free_usd) if free_usd is not None else None,
        "held_tokens": held, "spent_tokens": paid, "reserve_tokens": reserve,
    }
    selected = []
    targets, scopes = set(), set()
    deferred = {}
    ordered = sorted(tasks, key=lambda t: integer(t.get("priority", 0), "priority", None), reverse=True)
    for task in ordered:
        key = task["id"]
        depth = integer(task.get("depth", 1), "depth", 1)
        level = integer(task.get("complexity", 3), "complexity", 1)
        if level not in WORK_ESTIMATES:
            raise ValueError(f"Complexity for {key} must be on the 1..5 scale")
        parallel = task.get("parallelizable", True)
        if type(parallel) is not bool:
            raise ValueError("parallelizable must be boolean")
        missing = ids(task.get("depends_on", []), "depends_on") - done
        default_in, default_out = WORK_ESTIMATES[level]
        incoming = input_overhead + integer(task.get("input_tokens", default_in), "input_tokens")
        outgoing = output_overhead + integer(task.get("output_tokens", default_out), "output_tokens")
        tokens = incoming + outgoing
        usd = None
        if input_price is not None:
            usd = priced_usd(incoming, outgoing, input_price, output_price)
        target = task.get("target")
        required_scopes = ids(task.get("scopes", []), "scopes")

        if key in done:
            reason = "completed"
        elif key in reserved:
            reason = "already reserved"
        elif missing:
            reason = "requires completed tasks: " + ", ".join(sorted(missing))
        elif not parallel or level < min_complexity:
            reason = "coordinator work"
        elif depth > max_depth:
            reason = "depth limit"
        elif starts_remaining is not None and len(selected) >= starts_remaining:
            reason = "lifetime admission limit"
        elif len(selected) >= free_slots:
            reason = capacity_reason
        elif target and target in targets:
            reason = "another turn for this target is in the wave"
        elif scopes.intersection(required_scopes):
            reason = "another writer owns this scope in the wave"
        elif tokens == 0:
            reason = "positive token estimate required"
        elif free_tokens is not None and tokens > free_tokens:
            reason = "token budget or completion reserve"
        elif cost_error:
            reason = cost_error
        elif free_usd is not None and (free_usd == 0 or usd > free_usd):
            reason = "dollar budget or completion reserve"
        else:
            # Reserve scopes, seats and cost together. A rejected candidate
            # must never hide a later job that fits the remaining capacity.
            if target:
                targets.add(target)
            scopes.update(required_scopes)
            if free_tokens is not None:
                free_tokens -= tokens
            if free_usd is not None:
                free_usd -= usd
            selected.append({
                "id": key, "depth": depth, "complexity": level, "input_tokens": incoming,
                "output_tokens": outgoing, "tokens": tokens, "usd": float(usd) if usd is not None else None,
                "input_usd_per_million": input_price, "output_usd_per_million": output_price,
                "admitted_at": now.isoformat(),
            })
            continue
        deferred[key] = reason
    return {"n": len(selected), "selected": selected, "deferred": deferred, "limits": limits}
