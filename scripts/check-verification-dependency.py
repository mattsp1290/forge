import hashlib
import json
from pathlib import Path
import sys

pin = json.loads(Path('verification/dependency.json').read_text())
root = Path(sys.argv[1])
for name, expected in pin['files'].items():
    path = root / name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise SystemExit(f'Pinned Birbverify export mismatch at {name}')
print('Birbverify export matches ' + pin['revision'])
