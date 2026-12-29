"""Model calls and budgets span a Run, an interrupted execution and its Ticket."""

import os
import time

COUNTERS = ("calls", "input_tokens", "output_tokens", "tools")
ROLES = {
    "Router": {"Intent", "Routing"},
    "Leader": {"Advice", "Answer", "Plan", "ProjectPlan", "Revision"},
    "Engineer": {"Direction", "Batch", "Code", "RecordSpec"},
}


def actor_name(name):
    # In the original event schema only QA and the developer had two-letter codes.
    if len(name) == 2 and name.isupper() and name != "QA":
        return "Engineer"
    return name


def normalized(usage):
    if "roles" not in usage:
        return usage
    return {**usage, "roles": {actor_name(k): v for k, v in usage["roles"].items()}}


def totals(usages):
    result = dict.fromkeys(COUNTERS, 0)
    for u in usages:
        for key in result:
            result[key] += u.get(key, 0)
    return result


def light_planning(contract, request):
    """Keep routine reads and single, localized presentation edits on a configured lighter model."""
    if contract.__name__ in {"Advice", "Answer"}:
        return True
    if contract.__name__ != "ProjectPlan" or not request:
        return False
    return (
        request.get("已有项目")
        and request.get("定位")
        and len(request.get("原文条目", [])) == 1
        and not request.get("复现结果")
        and not request.get("上次计划错误")
    )


def reserve(agent, contract, limit, request=None):
    role = next((k for k, v in ROLES.items() if contract.__name__ in v), "QA")
    model = (
        getattr(agent.config, role.lower() + "_model", None)
        or os.getenv("ATOMS_" + role.upper() + "_MODEL")
        or agent.config.openai_model
    )
    light_model = getattr(agent.config, "light_leader_model", None)
    if light_model and light_planning(contract, request):
        model = light_model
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
