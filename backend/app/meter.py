"""Model calls and budgets span a Run, an interrupted execution and its Ticket."""

import os
import time

COUNTERS = ("calls", "input_tokens", "output_tokens", "tools")
ROLES = {
    "Router": {"Intent", "Routing"},
    "Leader": {"Advice", "Plan", "ProjectPlan", "Revision"},
    "ER": {"Direction", "Batch", "Code", "RecordSpec"},
}


def totals(usages):
    result = dict.fromkeys(COUNTERS, 0)
    for u in usages:
        for key in result:
            result[key] += u.get(key, 0)
    return result


def reserve(agent, contract, limit):
    role = next((k for k, v in ROLES.items() if contract.__name__ in v), "QA")
    model = (
        getattr(agent.config, role.lower() + "_model", None)
        or os.getenv("ATOMS_" + role.upper() + "_MODEL")
        or agent.config.openai_model
    )
    with agent.lock:
        u = agent.usage
        if model in u.get("unavailableModels", ()):
            model = agent.config.openai_model
        total = totals([getattr(agent, "prior", {}), u])
        remaining = min(78000 - u["output_tokens"], 156000 - total["output_tokens"])
        remaining -= getattr(agent, "_pending_tokens", 0)
        if u["calls"] >= 28 or total["calls"] >= 56 or remaining < 128:
            raise ValueError("Model budget exceeded")
        limit = min(limit, remaining)
        agent._pending_tokens = getattr(agent, "_pending_tokens", 0) + limit
        u["calls"] += 1
        by_role = u.setdefault("roles", {})
        entry = by_role.setdefault(role, dict(calls=0, seconds=0, input_tokens=0, output_tokens=0))
        entry["model"] = model
        entry["calls"] += 1
    return model, min(remaining, limit), entry, time.monotonic()


def finish(agent, entry, start, usage, limit):
    with agent.lock:
        agent._pending_tokens -= limit
        entry["seconds"] = round(entry["seconds"] + time.monotonic() - start, 2)
        if usage:
            for key in ("input_tokens", "output_tokens"):
                n = getattr(usage, key, 0) or 0
                agent.usage[key] += n
                entry[key] += n
