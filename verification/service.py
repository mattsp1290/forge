"""Private fixture adapter. Temporal owns admission; the target owns release."""

import asyncio
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from pydantic import Field
from temporalio import activity
from temporalio.client import Client, WorkflowUpdateFailedError
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.worker import Worker

from birbverify.contract import Id, Manifest, Record, Request, digest, eligible
from birbverify.policy import authorize
from birbverify.runner import Runner
from birbverify.target import rpc
from verification.workflow import EnvironmentQueue
from verification.diagnostics import diagnostic


class Submission(Record):
    conversation_id: str
    request: Request


class Cancellation(Record):
    conversation_id: str
    request_id: Id
    command_id: Id
    version: int = Field(ge=1)


class TargetActivities:
    def __init__(self, root):
        self.root = root

    @activity.defn(name="forge_target_state")
    async def inspect(self, payload: dict) -> dict:
        request = Request.model_validate(payload)
        request_id = request.request_id
        environment = rpc(self.root, "inspect")["environment"]
        attempt_id = rpc(self.root, "current_attempt", request_id=request_id)
        manifest = rpc(self.root, "result", request_id=request_id)
        event = "worker_interruption" if environment["state"] == "quarantined" else "cleanup" if manifest else "execution_observed" if attempt_id else "queue_wait"
        diagnostic(self.root, event, request, attempt_id)
        recovery_path = self.root / "recovery.json"
        recovery = json.loads(recovery_path.read_text()) if recovery_path.exists() else None
        return {"environment": environment, "attempt_id": attempt_id,
                "manifest": manifest, "recovery": recovery}


class Service:
    def __init__(self, root, client, config):
        self.root, self.client, self.config = root, client, config
        self.runner = Runner(root)
        self.handle = client.get_workflow_handle("forge-environment-fixture-local")

    async def start(self):
        try:
            await self.client.start_workflow(
                EnvironmentQueue.run, self.config["approval"],
                id="forge-environment-fixture-local", task_queue="birbforge-verification",
            )
        except WorkflowAlreadyStartedError:
            pass

    def principal(self, token):
        for principal, entry in self.config["owners"].items():
            if hmac.compare_digest(token, entry["token"]):
                return principal
        raise PermissionError("authentication_required")

    def access(self, principal, conversation_id):
        if conversation_id != self.config["owners"][principal]["conversation_id"]:
            raise PermissionError("conversation_denied")

    async def dispatch(self, path, principal, payload):
        if path == "/status":
            if payload != {}:
                raise ValueError("invalid_observation")
            cid = self.config["owners"][principal]["conversation_id"]
            snapshot = await self.handle.query(EnvironmentQueue.snapshot)
            phases = [row["phase"] for row in snapshot["requests"]
                      if row["principal"] == principal and row["conversation_id"] == cid]
            return {"conversationId": cid, "environment": snapshot["environment"]["state"],
                    "queued": phases.count("queued"), "running": phases.count("dispatching"),
                    "finished": phases.count("terminal")}
        if path == "/template":
            if set(payload) != {"conversation_id", "request_id"}:
                raise ValueError("invalid_template")
            self.access(principal, payload["conversation_id"])
            from birbverify.fixture import request as fixture_request
            request = fixture_request(self.root, payload["request_id"])
            data = request.model_dump(mode="json")
            data["goal_id"] = self.config["approval"]["goal_id"]
            data["candidate"] = self.config["approval"]["candidate"]
            return Request.model_validate(data).model_dump(mode="json")
        if path == "/admit":
            submission = Submission.model_validate(payload)
            self.access(principal, submission.conversation_id)
            authorize(submission.request, self.config["approval"])
            command = {**submission.model_dump(mode="json"), "principal": principal}
            result = await self.handle.execute_update(EnvironmentQueue.admit, command, id="admit-" + digest(command))
            diagnostic(self.root, "admitted", submission.request)
            return result
        if path == "/cancel":
            command = Cancellation.model_validate(payload)
            self.access(principal, command.conversation_id)
            data = {**command.model_dump(), "principal": principal}
            result = await self.handle.execute_update(EnvironmentQueue.cancel, data, id="cancel-" + digest(data))
            snapshot = await self.handle.query(EnvironmentQueue.snapshot)
            row = next(r for r in snapshot["requests"] if r["request"]["request_id"] == command.request_id)
            diagnostic(self.root, "cancel_requested", Request.model_validate(row["request"]), row["attempt_id"])
            return result
        if path == "/snapshot":
            if set(payload) != {"conversation_id"}:
                raise ValueError("invalid_observation")
            self.access(principal, payload["conversation_id"])
            snapshot = await self.handle.query(EnvironmentQueue.snapshot)
            current = self.config["approval"]
            rows = []
            for row in snapshot["requests"]:
                if row["conversation_id"] != payload["conversation_id"] or row["principal"] != principal:
                    continue
                request = Request.model_validate(row["request"])
                manifest = Manifest.model_validate(row["manifest"]) if row["manifest"] else None
                from birbverify.contract import Candidate
                valid = bool(manifest and request.plan_sha256 == current["plan_sha256"]
                             and request.authority.policy_revision == current["policy_revision"]
                             and eligible(request, manifest, Candidate.model_validate(current["candidate"]), self.runner.read_artifact))
                if manifest and manifest.outcome == "passed" and not valid:
                    diagnostic(self.root, "evidence_unavailable", request, row["attempt_id"])
                rows.append({**row, "eligible": valid, "superseded": request.candidate.model_dump(mode="json") != current["candidate"] or request.plan_sha256 != current["plan_sha256"]})
            return {**snapshot, "requests": rows}
        raise ValueError("unknown_action")


async def main(root: Path, address: str, port: int, mode: str):
    config = json.loads((root / "forge.json").read_text())
    client = await Client.connect(address)
    if mode == "worker":
        async with Worker(client, task_queue="birbforge-verification", workflows=[EnvironmentQueue],
                          activities=[TargetActivities(root).inspect]):
            await asyncio.Future()
    else:
        service = Service(root, client, config)
        await service.start()
        loop = asyncio.get_running_loop()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                try:
                    authorization = self.headers.get("Authorization", "")
                    principal = service.principal(authorization[7:] if authorization.startswith("Bearer ") else "")
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 65536:
                        raise ValueError("invalid_body")
                    payload = json.loads(self.rfile.read(size))
                    future = asyncio.run_coroutine_threadsafe(service.dispatch(self.path, principal, payload), loop)
                    result = future.result(timeout=35)
                    status = 200
                except PermissionError:
                    result, status = {"code": "access_denied"}, 403
                except WorkflowUpdateFailedError as error:
                    code = str(error.cause)
                    result, status = {"code": code}, 409 if any(c in code for c in ("conflict", "stale")) else 403
                except (ValueError, KeyError, TypeError):
                    result, status = {"code": "invalid_command"}, 400
                except Exception:
                    result, status = {"code": "acknowledgement_unknown_retry_same_request"}, 503
                encoded = json.dumps(result).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        server.daemon_threads = True
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            await asyncio.Future()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    os.umask(0o077)
    asyncio.run(main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]))
