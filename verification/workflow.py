"""Birbforge's bounded, installation-scoped environment queue."""

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

with workflow.unsafe.imports_passed_through():
    from birbverify.contract import Request, digest
    from birbverify.policy import authorize


@workflow.defn
class EnvironmentQueue:
    @workflow.init
    def __init__(self, installation: dict):
        self.installation = installation
        self.requests = {}
        self.keys = {}
        self.commands = {}
        self.order = []
        self.revision = 0
        self.environment = {"state": "unknown"}
        self.recoveries = []

    def changed(self):
        self.revision += 1

    @workflow.update
    def admit(self, command: dict) -> dict:
        try:
            request = Request.model_validate(command["request"])
            authorize(request, self.installation)
        except ValueError as error:
            raise ApplicationError("invalid_request") from error
        installation = self.installation
        if installation is None:
            raise ApplicationError("not_ready")
        if (
            command["principal"] != request.authority.principal
            or command["conversation_id"] != installation["conversation_id"]
            or request.goal_id != installation["goal_id"]
            or request.candidate.model_dump(mode="json") != installation["candidate"]
        ):
            raise ApplicationError("installation_denied")
        sha = digest(request)
        prior = self.keys.get(request.idempotency_key) or request.request_id
        if prior in self.requests:
            row = self.requests[prior]
            if row["sha256"] != sha:
                raise ApplicationError("identity_conflict")
            return {"request_id": prior, "sha256": sha}
        if len(self.requests) >= 32:
            raise ApplicationError("fixture_queue_capacity")
        if request.resources.deadline <= workflow.now():
            raise ApplicationError("deadline_expired")
        payload = request.model_dump(mode="json")
        self.requests[request.request_id] = {
            "request": payload, "sha256": sha,
            "conversation_id": command["conversation_id"],
            "principal": command["principal"], "phase": "queued",
            "version": 1, "attempt_id": None, "manifest": None,
            "cancellation": "none", "error": None, "outcome": None,
        }
        self.keys[request.idempotency_key] = request.request_id
        self.order.append(request.request_id)
        self.changed()
        return {"request_id": request.request_id, "sha256": sha}

    @workflow.update
    def cancel(self, command: dict) -> dict:
        key = command["command_id"]
        sha = digest(command)
        if key in self.commands:
            previous = self.commands[key]
            if previous["sha256"] != sha:
                raise ApplicationError("command_conflict")
            return previous["ack"]
        row = self.requests.get(command["request_id"])
        if row is None or row["principal"] != command["principal"] or row["conversation_id"] != command["conversation_id"]:
            raise ApplicationError("not_found")
        if row["version"] != command["version"]:
            raise ApplicationError("stale_action")
        if row["phase"] != "terminal" and row["cancellation"] == "none":
            row["cancellation"] = "requested"
            if row["phase"] == "queued":
                row.update(phase="terminal", cancellation="acknowledged", outcome="cancelled")
            row["version"] += 1
            self.changed()
        ack = {"request_id": command["request_id"], "cancellation": row["cancellation"]}
        self.commands[key] = {"sha256": sha, "ack": ack}
        return ack

    @workflow.query
    def snapshot(self) -> dict:
        return {"revision": self.revision, "environment": self.environment,
                "requests": list(self.requests.values()), "recoveries": self.recoveries}

    async def inspect(self, row):
        state = await workflow.execute_activity(
            "forge_target_state", row["request"],
            start_to_close_timeout=timedelta(seconds=15),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )
        if state.get("recovery") and state["recovery"] not in self.recoveries:
            self.recoveries.append(state["recovery"])
            self.changed()
        if self.environment != state["environment"]:
            self.environment = state["environment"]
            self.changed()
        for field in ("attempt_id", "manifest"):
            if state[field] is not None and row[field] != state[field]:
                row[field] = state[field]
                row["version"] += 1
                self.changed()
        if row["manifest"] and row["phase"] != "terminal":
            row["phase"] = "terminal"
            row["outcome"] = row["manifest"]["outcome"]
            row["cancellation"] = row["manifest"]["cancellation"]
            row["version"] += 1
            self.changed()
        return state

    @workflow.run
    async def run(self, installation: dict):
        self.installation = installation
        while True:
            await workflow.wait_condition(lambda: any(r["phase"] != "terminal" for r in self.requests.values()))
            identity = next(i for i in self.order if self.requests[i]["phase"] != "terminal")
            row = self.requests[identity]
            try:
                state = await self.inspect(row)
            except ActivityError:
                self.environment = {"state": "unknown"}
                self.changed()
                await asyncio.sleep(1)
                continue
            if state["environment"]["state"] != "free":
                await asyncio.sleep(1)
                continue
            if row["phase"] == "terminal":
                continue
            row["phase"] = "dispatching"
            row["version"] += 1
            self.changed()
            execution = workflow.start_activity(
                "verify_candidate", row["request"], task_queue="birbverify-fixture",
                start_to_close_timeout=timedelta(seconds=90),
                schedule_to_close_timeout=timedelta(seconds=180),
                heartbeat_timeout=timedelta(seconds=5),
                retry_policy=RetryPolicy(maximum_attempts=1),
                cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
            )
            cancel_sent = False
            while True:
                if row["cancellation"] == "requested" and not cancel_sent:
                    execution.cancel()
                    cancel_sent = True
                if execution.done():
                    try:
                        await execution
                    except (ActivityError, asyncio.CancelledError):
                        if row["error"] is None:
                            row["error"] = "execution_uncertain_reconcile_target"
                            self.changed()
                try:
                    state = await self.inspect(row)
                    if execution.done() and row["attempt_id"] is None and state["environment"]["state"] == "free":
                        row["phase"] = "terminal"
                        row["outcome"] = "cancelled" if cancel_sent else "inconclusive"
                        if cancel_sent:
                            row["cancellation"] = "acknowledged"
                        row["version"] += 1
                        self.changed()
                        break
                    if row["manifest"] and execution.done():
                        break
                except ActivityError:
                    self.environment = {"state": "unknown"}
                    self.changed()
                await asyncio.sleep(0.5)
