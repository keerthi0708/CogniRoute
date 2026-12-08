"""CogniRoute Streamlit dashboard. Reads everything from the FastAPI backend."""
import os
import time

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

API_URL = os.getenv("COGNIROUTE_API", "http://127.0.0.1:8000")

st.set_page_config(page_title="CogniRoute Dashboard", layout="wide")
st.title("CogniRoute")
st.caption("Security-aware cognitive load balancing for multi-agent AI systems")


def api_get(path, **params):
    try:
        response = requests.get(f"{API_URL}{path}", params=params, timeout=5)
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        return None


def render_task_output(task_body):
    """Display structured research answer and clickable sources for a task."""
    details = task_body.get("research_details") or {}
    sources = task_body.get("sources") or []

    if details:
        meta_parts = [
            f"Mode: `{details.get('mode', 'unknown')}`",
            f"Model: `{details.get('model') or '-'}`",
            f"Web search: `{details.get('search_status', 'skipped')}`",
        ]
        if details.get("search_query"):
            meta_parts.append(f"Query: `{details['search_query']}`")
        st.caption(" | ".join(meta_parts))

        if details.get("summary"):
            st.markdown("**Summary**")
            st.write(details["summary"])
        if details.get("key_findings"):
            st.markdown("**Key Findings**")
            for item in details["key_findings"]:
                st.markdown(f"- {item}")
        if details.get("analysis"):
            st.markdown("**Analysis**")
            st.write(details["analysis"])
        if details.get("error"):
            st.warning(details["error"])
        if not (details.get("summary") or details.get("analysis")):
            st.write(task_body.get("result", ""))
    else:
        st.write(task_body.get("result", ""))

    if sources:
        st.markdown("**Sources**")
        for idx, src in enumerate(sources, start=1):
            title = src.get("title") or "Untitled Source"
            url = src.get("url") or ""
            st.markdown(f"{idx}. [{title}]({url})")
            if src.get("snippet"):
                st.caption(src["snippet"])


# ------------------------------------------------------------- sidebar
research_status = api_get("/agents/research/status")

with st.sidebar:
    st.header("Controls")
    auto_refresh = st.checkbox("Auto-refresh every 5 seconds", value=False)
    st.button("Refresh now")

    if research_status:
        st.divider()
        st.subheader("Research Agent")
        state = research_status.get("status", "unconfigured")
        if state == "ready":
            st.success(f"Ready (Groq + Tavily) | `{research_status.get('model')}`")
        elif state == "llm_only":
            st.info(f"LLM only (Groq) | `{research_status.get('model')}`")
        else:
            st.warning("Fallback mode (set `GROQ_API_KEY` in `.env` for live AI)")

    st.divider()
    st.header("Submit a test task")
    with st.form("task_form", clear_on_submit=True):
        text = st.text_area("Task description", placeholder="Research recent trends in renewable energy")
        submitted = st.form_submit_button("Send task")
    if submitted:
        try:
            r = requests.post(f"{API_URL}/tasks", json={"description": text}, timeout=120)
            if r.ok:
                body = r.json()
                st.session_state["last_submitted_task"] = body
                if body.get("status") == "completed":
                    st.success(f"{body['selected_agent']} completed task #{body['task_id']}")
                else:
                    st.error(f"{body['selected_agent']} failed: {body.get('result')}")
            else:
                st.error(f"{r.status_code}: {r.json().get('detail', r.text)}")
        except requests.RequestException as exc:
            st.error(f"Could not reach the backend: {exc}")

    if "last_submitted_task" in st.session_state:
        with st.expander("Latest submitted output", expanded=True):
            render_task_output(st.session_state["last_submitted_task"])

# ---------------------------------------------------------------- data
stats = api_get("/stats")
agents = api_get("/agents")
tasks = api_get("/tasks", limit=500)

if stats is None or agents is None or tasks is None:
    st.error(f"Cannot reach the CogniRoute backend at {API_URL}. "
             "Start it with: uvicorn backend.main:app --port 8000")
    st.stop()

agents_df = pd.DataFrame(agents)
tasks_df = pd.DataFrame(tasks)

# ------------------------------------------------------------- metrics
by_status = stats["by_status"]
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Total tasks", stats["total_tasks"])
c2.metric("Completed", by_status.get("completed", 0))
c3.metric("Running now", by_status.get("running", 0))
c4.metric("Failed", by_status.get("failed", 0))
c5.metric("Rejected (invalid)", stats["rejected_requests"] + by_status.get("rejected", 0))
c6.metric("Avg duration (s)", stats["avg_duration"] if stats["avg_duration"] is not None else "-")

st.divider()

# -------------------------------------------------------------- charts
left, right = st.columns(2)

with left:
    st.subheader("Agent workload (now)")
    workload = agents_df.melt(id_vars="name", value_vars=["running", "max_concurrent"],
                              var_name="metric", value_name="tasks")
    workload["metric"] = workload["metric"].map({"running": "Running", "max_concurrent": "Capacity"})
    st.plotly_chart(px.bar(workload, x="name", y="tasks", color="metric", barmode="group",
                           labels={"name": "Agent", "tasks": "Tasks"}))

with right:
    st.subheader("Task distribution")
    if tasks_df.empty or tasks_df["selected_agent"].isna().all():
        st.info("No tasks yet.")
    else:
        dist = tasks_df.dropna(subset=["selected_agent"]).groupby("selected_agent").size().reset_index(name="tasks")
        st.plotly_chart(px.pie(dist, names="selected_agent", values="tasks"))

st.subheader("Agent performance")
p1, p2 = st.columns(2)
with p1:
    perf = agents_df.dropna(subset=["avg_duration"])
    if perf.empty:
        st.info("No completed tasks yet.")
    else:
        st.plotly_chart(px.bar(perf, x="name", y="avg_duration",
                               labels={"name": "Agent", "avg_duration": "Avg duration (s)"},
                               title="Average execution time"))
with p2:
    totals = agents_df.assign(total=agents_df["completed"] + agents_df["failed"])
    totals = totals[totals["total"] > 0]
    if totals.empty:
        st.info("No finished tasks yet.")
    else:
        totals["success_rate_%"] = (totals["completed"] / totals["total"] * 100).round(1)
        st.plotly_chart(px.bar(totals, x="name", y="success_rate_%", range_y=[0, 100],
                               labels={"name": "Agent"}, title="Success rate (%)"))

# ------------------------------------------------------------- research details
st.subheader("Research Results & Sources")
if tasks_df.empty:
    st.info("Submit a task to inspect its answer and sources.")
else:
    research_first = [t for t in tasks if t.get("selected_agent") == "Research Agent"]
    selectable = research_first if research_first else tasks
    labels = {
        t["id"]: f"#{t['id']} [{t.get('status')}] {t.get('selected_agent') or 'Unassigned'} — {t['description'][:70]}"
        for t in selectable
    }
    selected_id = st.selectbox(
        "Inspect task output",
        options=list(labels.keys()),
        format_func=lambda tid: labels[tid],
    )
    selected_task = next((t for t in selectable if t["id"] == selected_id), None)
    if selected_task:
        render_task_output(selected_task)

# ------------------------------------------------------------- history
st.subheader("Execution history")
if tasks_df.empty:
    st.info("No tasks submitted yet.")
else:
    finished = tasks_df.dropna(subset=["duration_seconds"])
    if not finished.empty:
        st.plotly_chart(px.scatter(finished, x="id", y="duration_seconds", color="selected_agent",
                                   labels={"id": "Task ID", "duration_seconds": "Duration (s)",
                                           "selected_agent": "Agent"},
                                   title="Duration per task"))
    columns = ["id", "created_at", "description", "task_category", "selected_agent",
               "status", "duration_seconds", "scheduler_score"]
    st.dataframe(tasks_df[columns])

with st.expander("Execution logs (latest 50)"):
    logs = api_get("/logs", limit=50)
    if logs:
        st.dataframe(pd.DataFrame(logs))
    else:
        st.write("No logs yet.")

if auto_refresh:
    time.sleep(5)
    st.rerun()
