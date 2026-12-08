"""Central settings for CogniRoute. Everything can be tuned here."""
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env from project root without overwriting already-exported environment variables.
load_dotenv(BASE_DIR / ".env", override=False)

# --- Storage -----------------------------------------------------------
DB_PATH = os.getenv("COGNIROUTE_DB", str(BASE_DIR / "cogniroute.db"))

# --- Agents ------------------------------------------------------------
AGENT_NAMES = ["Research Agent", "Security Agent", "Analysis Agent"]
MAX_CONCURRENT_PER_AGENT = 3      # how many tasks one agent may run at once
DEFAULT_AGENT = "Research Agent"  # used when no keyword matches

# --- Simulation (used by Security / Analysis agents) -------------------
SIM_MIN_SECONDS = float(os.getenv("COGNIROUTE_SIM_MIN", "1.0"))
SIM_MAX_SECONDS = float(os.getenv("COGNIROUTE_SIM_MAX", "3.0"))
FAILURE_RATE = float(os.getenv("COGNIROUTE_FAILURE_RATE", "0.0"))  # 0.0 - 1.0
OFF_SPECIALTY_PENALTY = 1.5       # agents are 1.5x slower outside their specialty
REFERENCE_DURATION = (SIM_MIN_SECONDS + SIM_MAX_SECONDS) / 2

# --- Scheduler ---------------------------------------------------------
# Final score = capability*W1 + (free capacity)*W2 + history*W3
WEIGHTS = {"capability": 0.40, "workload": 0.35, "history": 0.25}
BASE_CAPABILITY = 0.30            # every agent can do *something* with any task
NEUTRAL_HISTORY = 0.70            # history score for an agent with no past tasks
HISTORY_WINDOW = 20               # only the last N finished tasks count
QUEUE_TIMEOUT_SECONDS = float(os.getenv("COGNIROUTE_QUEUE_TIMEOUT", "30"))  # max wait when all agents are busy

# --- Security validation ----------------------------------------------
MIN_DESCRIPTION_LENGTH = 5
MAX_DESCRIPTION_LENGTH = 1000

# --- Research Agent (Groq + Tavily) -----------------------------------
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
DEFAULT_GROQ_TEMPERATURE = 0.2
DEFAULT_GROQ_MAX_TOKENS = 1024
DEFAULT_GROQ_MAX_RETRIES = 2
DEFAULT_TAVILY_SEARCH_MODE = "auto"
DEFAULT_TAVILY_SEARCH_DEPTH = "basic"
DEFAULT_TAVILY_MAX_RESULTS = 5
DEFAULT_RESEARCH_TIMEOUT_SECONDS = 30.0

_PLACEHOLDER_PREFIXES = ("your-", "your_", "<", "replace", "changeme", "placeholder")


def _clean_secret(value: Optional[str]) -> str:
    """Return a usable secret string, or '' if empty or an obvious placeholder."""
    if not value:
        return ""
    stripped = value.strip()
    lowered = stripped.lower()
    if not stripped or any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES):
        return ""
    return stripped


def get_groq_api_key() -> str:
    return _clean_secret(os.getenv("GROQ_API_KEY"))


def get_tavily_api_key() -> str:
    return _clean_secret(os.getenv("TAVILY_API_KEY"))


def get_groq_model() -> str:
    return os.getenv("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL


def get_groq_temperature() -> float:
    return float(os.getenv("GROQ_TEMPERATURE", str(DEFAULT_GROQ_TEMPERATURE)))


def get_groq_max_tokens() -> int:
    return int(os.getenv("GROQ_MAX_TOKENS", str(DEFAULT_GROQ_MAX_TOKENS)))


def get_groq_max_retries() -> int:
    return int(os.getenv("GROQ_MAX_RETRIES", str(DEFAULT_GROQ_MAX_RETRIES)))


def get_tavily_search_mode() -> str:
    mode = os.getenv("TAVILY_SEARCH_MODE", DEFAULT_TAVILY_SEARCH_MODE).strip().lower()
    return mode if mode in {"auto", "always", "never"} else DEFAULT_TAVILY_SEARCH_MODE


def get_tavily_search_depth() -> str:
    depth = os.getenv("TAVILY_SEARCH_DEPTH", DEFAULT_TAVILY_SEARCH_DEPTH).strip().lower()
    return depth if depth in {"basic", "advanced", "fast", "ultra-fast"} else DEFAULT_TAVILY_SEARCH_DEPTH


def get_tavily_max_results() -> int:
    raw = int(os.getenv("TAVILY_MAX_RESULTS", str(DEFAULT_TAVILY_MAX_RESULTS)))
    return max(1, min(raw, 10))


def get_research_timeout() -> float:
    raw = float(os.getenv("RESEARCH_TIMEOUT_SECONDS", str(DEFAULT_RESEARCH_TIMEOUT_SECONDS)))
    return max(1.0, raw)
