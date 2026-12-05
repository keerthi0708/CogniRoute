"""CogniRoute FastAPI backend."""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from backend import agents, classifier, database, scheduler, security
from backend.schemas import AvailabilityUpdate, TaskRequest, TaskResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app):
    database.init_db()
    yield


app = FastAPI(title="CogniRoute", version="1.0.0",
              description="Security-aware cognitive load balancing for multi-agent AI systems",
              lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tasks", response_model=TaskResponse)
def submit_task(request: TaskRequest):
    """Validate -> classify -> schedule -> execute -> store."""
    # 1. Security check
    try:
        description = security.validate_task(request.description)
    except security.TaskValidationError as exc:
        database.add_log("VALIDATION_REJECTED", str(exc), level="WARNING")
        raise HTTPException(status_code=400, detail=str(exc))

    # 2. Classify
    classification = classifier.classify(description)
    task_id = database.create_task(description, classification["best_agent"])
    database.add_log("TASK_RECEIVED", f"Best match: {classification['best_agent']}", task_id)

    # 3. Schedule
    decision = scheduler.schedule_with_wait(task_id, classification)
    if decision is None:
        reason = "No agent became available (all are switched off, or all stayed at full capacity until the wait timed out)."
        database.reject_task(task_id, reason)
        database.add_log("NO_AGENT_AVAILABLE", reason, task_id, level="WARNING")
        raise HTTPException(status_code=503, detail=reason)

    chosen = decision["agent"]
    matches = classification["matches"]
    on_specialty = (not classification["matched"]) or matches[chosen] == max(matches.values())
    database.add_log("AGENT_SELECTED", decision["reason"], task_id)

    # 4. Execute (simulated)
    started = time.perf_counter()
    try:
        result = agents.get_agent(chosen).execute(description, on_specialty)
        status = "completed"
    except Exception as exc:  # a failing agent must never crash the API
        result = str(exc)
        status = "failed"
    duration = time.perf_counter() - started

    # 5. Store
    database.complete_task(task_id, status, result, duration)
    database.add_log("TASK_" + status.upper(), f"{chosen} finished in {duration:.2f}s", task_id,
                     level="INFO" if status == "completed" else "ERROR")

    return TaskResponse(
        task_id=task_id,
        status=status,
        selected_agent=chosen,
        task_category=classification["best_agent"],
        rebalanced=not on_specialty,
        scheduler_score=decision["score"],
        reason=decision["reason"],
        result=result,
        duration_seconds=round(duration, 3),
    )


@app.get("/tasks")
def list_tasks(limit: int = Query(50, ge=1, le=500)):
    return database.list_tasks(limit)


@app.get("/tasks/{task_id}")
def get_task(task_id: int):
    task = database.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.get("/agents")
def list_agents():
    return database.get_agent_summary()


@app.patch("/agents/{agent_name}/availability")
def set_availability(agent_name: str, body: AvailabilityUpdate):
    if not database.set_agent_availability(agent_name, body.available):
        raise HTTPException(status_code=404, detail="Agent not found")
    database.add_log("AGENT_AVAILABILITY", f"{agent_name} available={body.available}")
    return {"agent": agent_name, "available": body.available}


@app.get("/stats")
def stats():
    return database.get_stats()


@app.get("/logs")
def logs(limit: int = Query(50, ge=1, le=500)):
    return database.list_logs(limit)
