"""Send a batch of sample tasks at the same time so the dashboard has data
and you can watch the scheduler balance the load.

Usage:  python scripts/send_sample_tasks.py
"""
import os
from concurrent.futures import ThreadPoolExecutor

import requests

API_URL = os.getenv("COGNIROUTE_API", "http://127.0.0.1:8000")

SAMPLE_TASKS = [
    "Scan the login service for security vulnerabilities",
    "Audit the firewall rules for risks",
    "Check the API for authentication weaknesses",
    "Investigate phishing attack patterns and threats",
    "Research recent trends in renewable energy",
    "Gather sources and summarize the history of cloud computing",
    "Find background articles about the EU AI Act",
    "Analyze the sales dataset and calculate average revenue",
    "Evaluate model performance metrics and forecast demand",
    "Create a dashboard of key statistics",
    "Write something about general topics",
    "Review encryption and password policy compliance",
]


def send(text):
    r = requests.post(f"{API_URL}/tasks", json={"description": text}, timeout=120)
    body = r.json()
    if r.ok:
        flag = " (rebalanced)" if body["rebalanced"] else ""
        return f"{body['selected_agent']:<15} {body['duration_seconds']:>5}s{flag}  <- {text}"
    return f"HTTP {r.status_code}: {body.get('detail')}  <- {text}"


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=len(SAMPLE_TASKS)) as pool:
        for line in pool.map(send, SAMPLE_TASKS):
            print(line)
