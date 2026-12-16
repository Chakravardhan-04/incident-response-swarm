"""Print an approval payload with a signed token. The key is read from a file, never from the command line.

usage: sign_approval.py KEYFILE ACTOR INCIDENT_ID PROPOSAL_ID [approve|reject]
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from incident_swarm.authz import sign_approval

keyfile, actor, incident, proposal, *rest = sys.argv[1:]
key = Path(keyfile).expanduser().read_text().strip()
print(
    json.dumps(
        {
            "operation": "approve",
            "actor_id": actor,
            "incident_id": incident,
            "proposal_id": proposal,
            "decision": rest[0] if rest else "approve",
            "approval_token": sign_approval(key, actor, f"{incident}:{proposal}"),
        }
    )
)
