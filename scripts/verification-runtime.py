"""Fresh disposable integration runtime. Never attaches to an old session."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from uuid import uuid4

from birbcrew.config import settings, write_private
from birbcrew.proof import Proof, wait_for

repo, producer = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
session = repo / '.local/verification-session.json'
if session.exists():
    raise RuntimeError('A verification session already exists. Inspect its owner before starting.')
proof = Proof(argparse.Namespace(mode='test', attestation=None))
processes = []


def interrupt(*_):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, interrupt)
signal.signal(signal.SIGINT, interrupt)
try:
    proof.boot()
    proof.stop('worker')
    proof.stop('gateway')
    config_path = proof.root / 'config.json'
    config = json.loads(config_path.read_text())
    config['interrupt_after_effect'] = False
    write_private(config_path, config)
    settings.cache_clear()
    proof.start_worker()
    proof.start_gateway()
    cid = str(uuid4())
    response = proof.client.post('/conversations', json={'id': cid})
    response.raise_for_status()
    root = proof.root / 'verification'
    environment = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'LANG': 'C.UTF-8',
        'PYTHONPATH': str(repo) + ':' + str(producer / 'src'),
        'DD_INSTRUMENT_SERVICE_WITH_APM': 'false', 'DD_INJECTION_ENABLED': 'false',
        'DD_TRACE_ENABLED': 'false', 'DD_INSTRUMENTATION_TELEMETRY_ENABLED': 'false'}
    python = str(producer / '.venv/bin/python')
    subprocess.run([python, '-m', 'verification.install', str(root), str(proof.root / 'clients.json'), cid], env=environment, cwd=repo, check=True)
    from birbcrew.proof import free_port
    api_port, gateway_port = free_port(), free_port()
    clients = json.loads((proof.root / 'clients.json').read_text())
    clients['verificationUrl'] = f'http://127.0.0.1:{api_port}'
    write_private(root / 'gateway.json', clients)
    environment.update(BIRBFORGE_BEANS_HUB=str(proof.root / 'beans' / 'hub'), BIRBFORGE_CHAT_PYTHON=sys.executable)
    environment.update(BIRBFORGE_CLIENT_CONFIG=str(root / 'gateway.json'), BIRBFORGE_PORT=str(gateway_port))
    address = config['temporal_address']
    commands = [
        [python, '-m', 'birbverify.target', str(root)],
        [python, '-m', 'verification.service', str(root), address, str(api_port), 'worker'],
        [python, '-m', 'verification.service', str(root), address, str(api_port), 'api'],
        [python, '-m', 'birbverify.temporal_worker', str(root), address],
        [str(repo / '.local/bin/node'), '--import', 'tsx', 'server/main.ts'],
    ]
    for index, command in enumerate(commands):
        with (root / f'process-{index}.log').open('w') as log:
            processes.append(subprocess.Popen(command, cwd=repo, env=environment, stdout=log, stderr=log))
    import httpx
    url = f'http://127.0.0.1:{gateway_port}'
    def ready():
        if any(p.poll() is not None for p in processes):
            raise RuntimeError('A verification service exited. Inspect private runtime logs.')
        return httpx.post(url + '/api/verification/snapshot', headers={'Authorization': 'Bearer ' + proof.tokens['owner']}, json={'conversation_id': cid}).status_code == 200
    wait_for(ready, 'verification gateway')
    write_private(session, {'url': url, 'tokens': proof.tokens, 'conversation_id': cid, 'fixture_root': str(root)})
    print('Fresh verification runtime ready. Private session in .local/verification-session.json.', flush=True)
    while all(p.poll() is None for p in processes):
        time.sleep(0.5)
    raise RuntimeError('A fixture process exited')
except KeyboardInterrupt:
    pass
finally:
    for process in reversed(processes):
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    for name in list(proof.processes):
        proof.stop(name)
    subprocess.run(['docker', 'rm', '-f', proof.container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    session.unlink(missing_ok=True)
