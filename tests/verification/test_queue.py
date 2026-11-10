import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from birbverify.contract import Manifest, Request, digest
from birbverify.fixture import ROOT, initialize, request, spawn, start_target, stop
from birbverify.runner import Runner
from birbverify.target import rpc
from birbverify.temporal_worker import Activities
from verification.service import Service, TargetActivities
from verification.workflow import EnvironmentQueue


async def until(predicate, seconds=40):
    async with asyncio.timeout(seconds):
        while not await predicate():
            await asyncio.sleep(0.1)


@pytest.mark.asyncio
async def test_contract_json_boundary():
    fixtures = ROOT / 'contracts/v1'
    for model in (Request, Manifest):
        assert model.model_json_schema() == json.loads((fixtures / f'{model.__name__.lower()}.schema.json').read_text())
        raw = (fixtures / f'{model.__name__.lower()}.example.json').read_text()
        encoded = subprocess.check_output([str(Path('.local/bin/node').resolve()), '-e', 'let s="";process.stdin.on("data",c=>s+=c);process.stdin.on("end",()=>process.stdout.write(JSON.stringify(JSON.parse(s))))'], input=raw.encode())
        assert model.model_validate_json(encoded) == model.model_validate_json(raw)
    canonical = Request.model_validate_json((fixtures / 'request.example.json').read_text())
    assert digest(canonical) == (fixtures / 'canonical.example.sha256').read_text().strip()
    no_default = canonical.model_dump(mode='json')
    del no_default['candidate']['artifact_sha256']
    no_default['resources']['deadline'] = '2030-01-01T00:00:00+00:00'
    assert digest(Request.model_validate(no_default)) == digest(canonical)
    for path in fixtures.glob('reject-*.json'):
        with pytest.raises(ValueError):
            Request.model_validate_json(path.read_text())


@pytest.mark.asyncio
async def test_durable_queue(tmp_path):
    root = tmp_path / 'fixture'
    installation = initialize(root)
    target = start_target(root)
    first = request(root, 'queue-first')
    approval = {**installation, 'conversation_id': '11111111-1111-4111-8111-111111111111',
                'goal_id': first.goal_id, 'candidate': first.candidate.model_dump(mode='json')}
    config = {'approval': approval, 'owners': {'fixture-owner': {'token': 'x' * 40, 'conversation_id': approval['conversation_id']}}}
    try:
        async with await WorkflowEnvironment.start_local(dev_server_existing_path=str(ROOT / '.proof/bin/temporal'), dev_server_database_filename=str(root / 'temporal.sqlite'), dev_server_log_level='error') as temporal:
            service = Service(root, temporal.client, config)
            await service.start()
            worker = Worker(temporal.client, task_queue='birbforge-verification', workflows=[EnvironmentQueue], activities=[TargetActivities(root).inspect])
            async with worker:
                verifier = Worker(temporal.client, task_queue='birbverify-fixture', activities=[Activities(root).verify])
                async with verifier:
                    submit = {'conversation_id': approval['conversation_id'], 'request': first.model_dump(mode='json')}
                    admitted = await service.dispatch('/admit', 'fixture-owner', submit)
                    assert await service.dispatch('/admit', 'fixture-owner', submit) == admitted
                    second = request(root, 'queue-second')
                    await service.dispatch('/admit', 'fixture-owner', {**submit, 'request': second.model_dump(mode='json')})
                    async def completed():
                        snap = await service.dispatch('/snapshot', 'fixture-owner', {'conversation_id': approval['conversation_id']})
                        return len(snap['requests']) == 2 and all(r['phase'] == 'terminal' for r in snap['requests'])
                    await until(completed)
                    snapshot = await service.dispatch('/snapshot', 'fixture-owner', {'conversation_id': approval['conversation_id']})
                    assert all(r['eligible'] for r in snapshot['requests'])
                    assert len(rpc(root, 'inspect')['operations']) == 2
                    assert snapshot['requests'][0]['manifest']['finished_at'] <= snapshot['requests'][1]['manifest']['started_at']
    finally:
        stop(target)
