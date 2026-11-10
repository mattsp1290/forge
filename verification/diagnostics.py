"""Local envelopes for later Datadog adaptation. No exporter is configured."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from birbverify.contract import Commit, Id, Record, Request, RequestId


class Diagnostic(Record):
    timestamp: datetime
    service: Literal['birbforge'] = 'birbforge'
    event: Literal['admitted', 'queue_wait', 'execution_observed', 'worker_interruption',
                   'cancel_requested', 'cleanup', 'evidence_unavailable']
    request_id: RequestId
    attempt_id: Id | None
    correlation_id: Id
    candidate: Commit
    environment: Literal['fixture-local'] = 'fixture-local'
    metric_tags: dict[Literal['service', 'environment'], str]


def diagnostic(root: Path, event: str, request: Request, attempt_id=None):
    record = Diagnostic(timestamp=datetime.now(UTC), event=event,
        request_id=request.request_id, attempt_id=attempt_id,
        correlation_id=request.correlation_id, candidate=request.candidate.commit,
        metric_tags={'service': 'birbforge', 'environment': 'fixture-local'})
    with (root / 'forge-diagnostics.jsonl').open('a') as stream:
        stream.write(record.model_dump_json() + '\n')
