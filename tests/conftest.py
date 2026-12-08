"""Test setup: use a throw-away database and fast simulated agents."""
import os
import tempfile

# These must be set BEFORE the backend is imported.
os.environ["COGNIROUTE_DB"] = os.path.join(tempfile.mkdtemp(), "test_cogniroute.db")
os.environ["COGNIROUTE_SIM_MIN"] = "0.01"
os.environ["COGNIROUTE_SIM_MAX"] = "0.02"
os.environ["COGNIROUTE_FAILURE_RATE"] = "0"
os.environ["GROQ_API_KEY"] = ""
os.environ["TAVILY_API_KEY"] = ""

import pytest
from fastapi.testclient import TestClient

from backend import database
from backend.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        database.reset_db()
        yield c
