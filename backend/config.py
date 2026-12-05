"""Central settings for CogniRoute. Everything can be tuned here."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# --- Storage -----------------------------------------------------------
DB_PATH = os.getenv("COGNIROUTE_DB", str(BASE_DIR / "cogniroute.db"))

# --- Agents ------------------------------------------------------------
AGENT_NAMES = ["Research Agent", "Security Agent", "Analysis Agent"]
MAX_CONCURRENT_PER_AGENT = 3      # how many tasks one agent may run at once
DEFAULT_AGENT = "Research Agent"  # used when no keyword matches

# --- Simulation (no real AI calls are made) ----------------------------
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
