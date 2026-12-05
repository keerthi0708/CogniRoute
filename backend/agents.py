"""Three simulated agents. No real AI or network calls - they just sleep and
return a templated result, so the whole project runs offline for free."""
import random
import time

from backend import config


class Agent:
    def __init__(self, name, keywords, result_template):
        self.name = name
        self.keywords = keywords
        self.result_template = result_template

    def execute(self, description, on_specialty=True):
        """Pretend to work on the task. Returns a result string."""
        delay = random.uniform(config.SIM_MIN_SECONDS, config.SIM_MAX_SECONDS)
        if not on_specialty:
            delay *= config.OFF_SPECIALTY_PENALTY
        time.sleep(delay)

        if random.random() < config.FAILURE_RATE:
            raise RuntimeError(f"{self.name} failed (simulated failure)")

        preview = description if len(description) <= 80 else description[:77] + "..."
        return self.result_template.format(task=preview, n=random.randint(3, 7))


# Keywords are word *prefixes* ("secur" matches security/secure/securing).
# Entries containing a space are matched as phrases.
AGENTS = {
    "Research Agent": Agent(
        "Research Agent",
        ["research", "search", "find", "investigat", "survey", "literature",
         "summar", "gather", "collect", "sources", "trend", "market", "study",
         "explor", "look up", "overview", "background", "article", "paper", "news"],
        "[Research Agent] Researched '{task}'. Simulated output: collected {n} "
        "relevant sources and wrote a short summary.",
    ),
    "Security Agent": Agent(
        "Security Agent",
        ["secur", "vulnerab", "threat", "malware", "attack", "exploit", "phishing",
         "firewall", "encrypt", "authent", "breach", "penetration", "pentest",
         "audit", "risk", "cve", "ransomware", "intrusion", "malicious", "password",
         "access control", "complian", "scan", "xss", "sql injection", "virus",
         "privacy", "leak", "hardening", "incident", "forensic", "ddos"],
        "[Security Agent] Reviewed '{task}'. Simulated output: found {n} "
        "potential risk areas and recommended mitigations.",
    ),
    "Analysis Agent": Agent(
        "Analysis Agent",
        ["analy", "data", "statistic", "metric", "calculat", "forecast", "predict",
         "evaluat", "performance", "correlation", "regression", "visualiz", "chart",
         "dashboard", "benchmark", "optimi", "insight", "average", "percentage"],
        "[Analysis Agent] Analysed '{task}'. Simulated output: evaluated key "
        "metrics and produced {n} insights.",
    ),
}


def get_agent(name):
    return AGENTS[name]
