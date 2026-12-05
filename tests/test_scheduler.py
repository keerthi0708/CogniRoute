"""Unit tests for the scheduling algorithm (no database or API needed)."""
from backend.scheduler import score_agents

EQUAL = {"Research Agent": 1 / 3, "Security Agent": 1 / 3, "Analysis Agent": 1 / 3}
SECURITY_TASK = {"Research Agent": 0.0, "Security Agent": 1.0, "Analysis Agent": 0.0}


def idle(running=0, available=True):
    return {"available": available, "running": running, "max_concurrent": 3}


def all_idle():
    return {"Research Agent": idle(), "Security Agent": idle(), "Analysis Agent": idle()}


def test_capability_wins_when_everything_else_is_equal():
    ranked = score_agents(SECURITY_TASK, all_idle(), {})
    assert ranked[0]["agent"] == "Security Agent"


def test_busy_agent_loses_when_capability_is_equal():
    states = all_idle()
    states["Research Agent"] = idle(running=2)
    states["Security Agent"] = idle(running=2)
    ranked = score_agents(EQUAL, states, {})
    assert ranked[0]["agent"] == "Analysis Agent"


def test_full_agent_is_skipped_and_work_overflows():
    states = all_idle()
    states["Security Agent"] = idle(running=3)  # at capacity
    ranked = score_agents(SECURITY_TASK, states, {})
    assert "Security Agent" not in [r["agent"] for r in ranked]


def test_unavailable_agent_is_skipped():
    states = all_idle()
    states["Security Agent"] = idle(available=False)
    ranked = score_agents(SECURITY_TASK, states, {})
    assert "Security Agent" not in [r["agent"] for r in ranked]


def test_poor_history_lowers_the_score():
    history = {"Security Agent": {"count": 10, "success_rate": 0.2, "avg_duration": 10.0},
               "Research Agent": {"count": 10, "success_rate": 1.0, "avg_duration": 0.5}}
    ranked = score_agents(EQUAL, all_idle(), history)
    assert ranked[0]["agent"] != "Security Agent"


def test_no_usable_agent_returns_empty_list():
    states = {n: idle(available=False) for n in EQUAL}
    assert score_agents(EQUAL, states, {}) == []
