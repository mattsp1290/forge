import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import urllib.error
import urllib.request

import pytest
from temporalio.testing import WorkflowEnvironment

from birbverify.contract import Manifest, digest
from birbverify.fixture import ROOT, initialize, request, start_target, stop
from birbverify.runner import Runner
from birbverify.target import TargetError, rpc

REPO = Path(__file__).resolve().parents[2]
CID = '11111111-1111-4111-8111-111111111111'
OTHER = '22222222-2222-4222-8222-222222222222'


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


async def until(predicate, timeout=50):
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.1)


class Rig:
    def __init__(self, root, address):
        self.root, self.address = root, address
        self.processes = {}
        self.api_port, self.port = free_port(), free_port()
        self.owner, self.stranger = secrets.token_hex(32), secrets.token_hex(32)
        installation = initialize(root)
        first = request(root, 'loss', slow=True)
        installation['pause_after_effect'] = ['loss']
        (root / 'installation.json').write_text(json.dumps(installation))
        self.config = {'approval': {**installation, 'conversation_id': CID, 'goal_id': first.goal_id,
                                   'candidate': first.candidate.model_dump(mode='json')},
                       'owners': {'fixture-owner': {'token': self.owner, 'conversation_id': CID},
                                  'stranger': {'token': self.stranger, 'conversation_id': OTHER}}}
        self.save_config()
        (root / 'gateway.json').write_text(json.dumps({'url': 'http://127.0.0.1:1',
            'verificationUrl': f'http://127.0.0.1:{self.api_port}', 'tokens': {'owner': self.owner, 'stranger': self.stranger}}))
        self.environment = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'LANG': 'C.UTF-8',
            'PYTHONPATH': str(REPO) + ':' + str(ROOT / 'src'), 'PYTHONUNBUFFERED': '1',
            'DD_INSTRUMENT_SERVICE_WITH_APM': 'false', 'DD_INJECTION_ENABLED': 'false', 'DD_TRACE_ENABLED': 'false', 'DD_INSTRUMENTATION_TELEMETRY_ENABLED': 'false',
            'BIRBFORGE_CLIENT_CONFIG': str(root / 'gateway.json'), 'BIRBFORGE_PORT': str(self.port)}
        self.target = start_target(root)

    def save_config(self):
        (self.root / 'forge.json').write_text(json.dumps(self.config))

    def launch(self, name):
        if name == 'gateway':
            command = [str(REPO / '.local/bin/node'), '--import', 'tsx', 'server/main.ts']
        elif name == 'verifier':
            command = [sys.executable, '-m', 'birbverify.temporal_worker', str(self.root), self.address]
        else:
            command = [sys.executable, '-m', 'verification.service', str(self.root), self.address, str(self.api_port), name]
        with (self.root / f'{name}.log').open('ab') as log:
            self.processes[name] = subprocess.Popen(command, cwd=REPO, env=self.environment, stdout=log, stderr=log)

    def kill(self, name):
        stop(self.processes[name])
        assert self.processes[name].returncode == -9

    async def post(self, action, data, token=None):
        def perform():
            req = urllib.request.Request(f'http://127.0.0.1:{self.port}/api/verification/{action}',
                data=json.dumps(data).encode(), headers={'Authorization': 'Bearer ' + (self.owner if token is None else token), 'Content-Type': 'application/json'})
            try:
                with urllib.request.urlopen(req, timeout=45) as response:
                    raw = response.read().decode()
                    return response.status, json.loads(raw) if action != 'events' else raw
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read())
        return await asyncio.to_thread(perform)

    async def snapshot(self):
        status, data = await self.post('snapshot', {'conversation_id': CID})
        assert status == 200, data
        return data

    async def row(self, identity):
        return next(r for r in (await self.snapshot())['requests'] if r['request']['request_id'] == identity)

    async def ready(self):
        try:
            return (await self.post('snapshot', {'conversation_id': CID}))[0] == 200
        except OSError:
            return False

    async def submit(self, identity):
        payload = {'conversation_id': CID, 'request': request(self.root, identity, slow=True).model_dump(mode='json')}
        status, result = await self.post('admit', payload)
        assert status == 200, result
        return payload, result

    def close(self):
        for process in self.processes.values():
            stop(process)
        stop(self.target)


@pytest.mark.asyncio
async def test_process_loss_fence_cancellation_and_evidence(tmp_path):
    root = tmp_path / 'proof'
    root.mkdir(mode=0o700)
    async with await WorkflowEnvironment.start_local(dev_server_existing_path=str(ROOT / '.proof/bin/temporal'), dev_server_database_filename=str(root / 'temporal.sqlite'), dev_server_log_level='error') as temporal:
        rig = Rig(root / 'installation', temporal.client.service_client.config.target_host)
        observations = []
        try:
            for name in ('worker', 'api', 'gateway', 'verifier'):
                rig.launch(name)
            await until(rig.ready)
            assert (await rig.post('snapshot', {'conversation_id': CID}, 'invalid'))[0] == 401
            assert (await rig.post('snapshot', {'conversation_id': CID}, rig.stranger))[0] == 403
            assert (await rig.post('admit', {'conversation_id': CID, 'manifest': {}}))[0] == 400
            payload, admitted = await rig.submit('loss')
            rig.kill('gateway')
            rig.launch('gateway')
            await until(rig.ready)
            assert await rig.post('admit', payload) == (200, admitted)
            changed = json.loads(json.dumps(payload))
            changed['request']['correlation_id'] = 'changed'
            assert (await rig.post('admit', changed))[0] == 409
            assert len((await rig.snapshot())['requests']) == 1
            observations.append('Gateway restart and discarded admission acknowledgement converge on one immutable request; changed payload conflicts.')
            await rig.submit('waiter')
            await rig.submit('cancel-queued')
            async def acquired():
                return rpc(rig.root, 'current_attempt', request_id='loss') is not None
            await until(acquired)
            attempt = rpc(rig.root, 'current_attempt', request_id='loss')
            async def effect():
                return (rig.root / f'{attempt}.effect-committed').exists()
            await until(effect)
            assert (await rig.row('waiter'))['attempt_id'] is None
            rig.kill('worker')
            rig.launch('worker')
            await until(rig.ready)
            assert (await rig.row('loss'))['request']['request_id'] == 'loss'
            assert (await rig.row('waiter'))['phase'] == 'queued'
            assert rpc(rig.root, 'current_attempt', request_id='waiter') is None
            observations.append('SIGKILL and restart of Birbforge workflow worker retain queue order and identities while first activity is held after a committed effect.')
            queued = await rig.row('cancel-queued')
            command = {'conversation_id': CID, 'request_id': 'cancel-queued', 'version': queued['version'], 'command_id': 'cancel-queued-command'}
            ack = await rig.post('cancel', command)
            assert ack[0] == 200
            assert await rig.post('cancel', command) == ack
            assert (await rig.row('cancel-queued'))['attempt_id'] is None
            assert (await rig.row('cancel-queued'))['cancellation'] == 'acknowledged'
            assert (await rig.post('cancel', {**command, 'command_id': 'stale'}))[0] == 409
            assert (await rig.post('cancel', {**command, 'command_id': 'cross-owner'}, rig.stranger))[0] == 403
            runner = Runner(rig.root)
            context = runner.context(attempt)
            owner = context['owner']
            op = {**owner, 'request_id': 'loss', 'operation_id': 'loss.apply',
                  'candidate': payload['request']['candidate']['commit'],
                  'payload_sha256': digest({'request': digest(request(rig.root, 'loss', slow=True)), 'candidate': payload['request']['candidate']['commit']})}
            op['payload_sha256'] = digest({'request': digest(__import__('birbverify.contract', fromlist=['Request']).Request.model_validate(payload['request'])), 'candidate': payload['request']['candidate']['commit']})
            (rig.root / 'stale-operation.json').write_text(json.dumps(op))
            with (rig.root / 'stale.log').open('w') as log:
                stale = subprocess.Popen([sys.executable, '-m', 'birbverify.stale_probe', str(rig.root)], env=rig.environment, stdout=log, stderr=log)
            async def stale_ready():
                return (rig.root / 'stale-ready').exists()
            await until(stale_ready)
            rig.kill('verifier')
            rpc(rig.root, 'uncertain', **owner)
            (rig.root / 'stale-go').touch()
            await asyncio.to_thread(stale.wait, 10)
            assert stale.returncode == 0 and (rig.root / 'stale-result').read_text() == 'fenced'
            before = rpc(rig.root, 'inspect')['environment']['candidate']
            from birbverify.contract import Request
            manifest = runner.finalize(Request.model_validate(payload['request']), context, [], 'inconclusive', termination='unknown', before=before, reason='worker_lost')
            async def loss_recorded():
                return (await rig.row('loss'))['manifest'] is not None
            await until(loss_recorded)
            loss = await rig.row('loss')
            assert loss['manifest']['outcome'] == 'inconclusive'
            assert all(check['outcome'] == 'not_run' for check in loss['manifest']['checks'])
            assert (await rig.snapshot())['environment']['state'] == 'quarantined'
            assert (await rig.row('waiter'))['phase'] == 'queued'
            with pytest.raises(TargetError):
                rpc(rig.root, 'stop', **owner)
            with pytest.raises(TargetError):
                rpc(rig.root, 'release', **owner)
            observations.append('Actual verifier SIGKILL yields terminal worker_lost inconclusive with not-run checks. A stale live probe is fenced and second request has no acquired attempt in quarantine.')
            absent = subprocess.run(['docker', 'container', 'inspect', f'birbverify-{attempt}'], capture_output=True)
            assert absent.returncode != 0 and b'No such container' in absent.stderr
            key = (rig.root / 'supervisor.key').read_text()
            rpc(rig.root, 'recover', **owner, recovery_key=key)
            rpc(rig.root, 'cleanup', **owner)
            rpc(rig.root, 'release', **owner, recovery_key=key)
            recovery = {'attempt_id': attempt, 'worker_exit': -9, 'stale_exit': stale.returncode,
                        'container_absent': True, 'target_state': rpc(rig.root, 'inspect')['environment']['state'],
                        'original_manifest_sha256': digest(manifest)}
            (rig.root / 'recovery.json').write_text(json.dumps(recovery))
            assert recovery['target_state'] == 'free'
            assert Manifest.model_validate(rpc(rig.root, 'result', request_id='loss')) == manifest
            rig.launch('verifier')
            async def passed():
                return (await rig.row('waiter'))['eligible']
            await until(passed, 60)
            waiter = await rig.row('waiter')
            assert waiter['manifest']['attempt_number'] == 1
            assert len(rpc(rig.root, 'inspect')['operations']) == 2
            observations.append('Separate fixture supervisor confirms killed worker, fenced probe and absent container, then target stop/cleanup/release. Waiter passes on acquired attempt one; old manifest is unchanged.')
            await rig.submit('cancel-running')
            async def running():
                current = rpc(rig.root, 'current_attempt', request_id='cancel-running')
                if not current:
                    return False
                inspection = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', f'birbverify-{current}'], capture_output=True)
                return inspection.returncode == 0 and inspection.stdout.strip() == b'true'
            await until(running)
            running_row = await rig.row('cancel-running')
            command = {'conversation_id': CID, 'request_id': 'cancel-running', 'version': running_row['version'], 'command_id': 'running-command'}
            responses = await asyncio.gather(rig.post('cancel', command), rig.post('cancel', command))
            assert responses[0] == responses[1] and responses[0][0] == 200
            assert responses[0][1]['cancellation'] == 'requested'
            async def acknowledged():
                return (await rig.row('cancel-running'))['cancellation'] == 'acknowledged'
            await until(acknowledged)
            cancelled = await rig.row('cancel-running')
            assert cancelled['manifest']['outcome'] == 'cancelled'
            assert cancelled['manifest']['termination'] == 'confirmed'
            observations.append('Queued cancellation creates no attempt. Raced duplicate running cancellation reports requested before target-confirmed cancelled manifest with stop and cleanup.')
            artifact = waiter['manifest']['checks'][0]['artifacts'][0]
            path = rig.root / 'artifacts' / artifact['id']
            original = path.read_bytes()
            path.unlink()
            assert not (await rig.row('waiter'))['eligible']
            path.write_bytes(b'corrupt')
            assert not (await rig.row('waiter'))['eligible']
            path.write_bytes(original)
            rig.kill('api')
            rig.config['approval']['candidate']['commit'] = rig.config['approval']['passing']
            rig.config['approval']['candidate']['pr_head'] = rig.config['approval']['passing']
            rig.config['approval']['plan_sha256'] = '0' * 64
            rig.save_config()
            rig.launch('api')
            await until(rig.ready)
            historical = await rig.row('waiter')
            assert historical['superseded'] and not historical['eligible']
            assert historical['manifest'] == waiter['manifest']
            observation = {'threadId': CID, 'runId': 'observe', 'messages': [], 'tools': [], 'context': [], 'state': {}, 'forwardedProps': {}}
            status, events = await rig.post('events', observation)
            assert status == 200 and 'STATE_SNAPSHOT' in events and 'RUN_FINISHED' in events
            assert len((await rig.snapshot())['requests']) == 4
            observations.append('Observer reattach never resubmits. Required artifact removal/corruption and changed current candidate/approved plan block eligibility without rewriting manifests.')
            if os.environ.get('BIRBFORGE_QUEUE_EVIDENCE'):
                Path(os.environ['BIRBFORGE_QUEUE_EVIDENCE']).write_text(json.dumps({'observations': observations, 'recovery': recovery, 'snapshot': await rig.snapshot()}, indent=2))
        finally:
            rig.close()
