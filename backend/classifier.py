"""Keyword-based task classifier: decides which agent suits a task best."""
import re

from backend import config
from backend.agents import AGENTS

# If two agents match equally well, prefer them in this order
# (security first - this is a security-aware system).
TIE_BREAK_ORDER = ["Security Agent", "Analysis Agent", "Research Agent"]


def classify(description):
    """Return keyword matches, each agent's share of the matches and the best agent."""
    lowered = description.lower()
    tokens = re.findall(r"[a-z0-9]+", lowered)

    matches = {}
    for name, agent in AGENTS.items():
        count = 0
        for keyword in agent.keywords:
            if " " in keyword:
                if keyword in lowered:
                    count += 1
            elif any(token.startswith(keyword) for token in tokens):
                count += 1
        matches[name] = count

    total = sum(matches.values())
    if total == 0:
        # Nothing matched: every agent is equally suitable, so load decides.
        shares = {name: 1 / len(matches) for name in matches}
        return {"best_agent": config.DEFAULT_AGENT, "matches": matches,
                "shares": shares, "matched": False}

    shares = {name: count / total for name, count in matches.items()}
    top = max(matches.values())
    best = next(n for n in TIE_BREAK_ORDER if matches[n] == top)
    return {"best_agent": best, "matches": matches, "shares": shares, "matched": True}
