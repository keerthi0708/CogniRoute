"""Adaptive scheduler.

For every available agent it computes a score from three things:
  1. capability - how well the agent matches the task (from the classifier)
  2. workload   - how much free capacity the agent has right now
  3. history    - the agent's recent success rate and speed
The agent with the highest score gets the task. Agents that are switched off
or already full are skipped (availability).
"""
import threading
import time

from backend import config, database

# Makes "pick an agent + reserve it" one atomic step, so two requests arriving
# at the same moment cannot both grab the last free slot.
_lock = threading.Lock()


def score_agents(shares, states, history):
    """Pure function: rank the usable agents (best first)."""
    ranked = []
    for name, state in states.items():
        if not state["available"]:
            continue
        if state["running"] >= state["max_concurrent"]:
            continue

        capability = config.BASE_CAPABILITY + (1 - config.BASE_CAPABILITY) * shares.get(name, 0.0)
        workload = 1 - state["running"] / state["max_concurrent"]

        h = history.get(name)
        if h and h["count"] > 0:
            speed = 1 / (1 + h["avg_duration"] / config.REFERENCE_DURATION)
            history_score = 0.6 * h["success_rate"] + 0.4 * speed
        else:
            history_score = config.NEUTRAL_HISTORY

        w = config.WEIGHTS
        score = w["capability"] * capability + w["workload"] * workload + w["history"] * history_score
        ranked.append({
            "agent": name,
            "score": round(score, 4),
            "capability": round(capability, 3),
            "workload": round(workload, 3),
            "history": round(history_score, 3),
            "running": state["running"],
            "max_concurrent": state["max_concurrent"],
        })

    ranked.sort(key=lambda r: r["score"], reverse=True)
    return ranked


def schedule(task_id, classification):
    """Pick the best agent for the task and reserve it. Returns None if no agent is usable."""
    with _lock:
        states = database.get_agent_states()
        history = database.get_agent_history()
        ranked = score_agents(classification["shares"], states, history)
        if not ranked:
            return None

        best = ranked[0]
        reason = (f"{best['agent']} scored {best['score']} "
                  f"(capability {best['capability']}, free capacity {best['workload']}, "
                  f"history {best['history']}; running {best['running']}/{best['max_concurrent']})")
        database.assign_agent(task_id, best["agent"], best["score"], reason)
        return {"agent": best["agent"], "score": best["score"], "reason": reason}


def schedule_with_wait(task_id, classification):
    """Like schedule(), but if every agent is merely *busy* the task waits in a
    simple queue (up to QUEUE_TIMEOUT_SECONDS). If no agent is switched on at
    all, or the wait times out, returns None."""
    deadline = time.monotonic() + config.QUEUE_TIMEOUT_SECONDS
    while True:
        decision = schedule(task_id, classification)
        if decision is not None:
            return decision
        if not any(a["available"] for a in database.get_agent_summary()):
            return None  # nobody is switched on - waiting would be pointless
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.2)
