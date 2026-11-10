"""Install one approved synthetic candidate using generated local credentials."""

import json
import os
import sys
from pathlib import Path

from birbverify.fixture import initialize, request

os.umask(0o077)
root, clients_file, conversation_id = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
installation = initialize(root)
clients = json.loads(clients_file.read_text())
req = request(root, 'installed-template', slow=True)
approval = {**installation, 'goal_id': req.goal_id, 'conversation_id': conversation_id,
            'candidate': req.candidate.model_dump(mode='json')}
owners = {'fixture-owner': {'token': clients['tokens']['owner'], 'conversation_id': conversation_id},
          'stranger': {'token': clients['tokens']['stranger'], 'conversation_id': '22222222-2222-4222-8222-222222222222'}}
(root / 'forge.json').write_text(json.dumps({'approval': approval, 'owners': owners}))
