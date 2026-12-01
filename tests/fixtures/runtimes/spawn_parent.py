"""Helper 'parent': starts the fake engine inside a ProcessTree, prints PIDs, then sleeps.

Killing this process must take the whole tree down (Windows Job Object KILL_ON_JOB_CLOSE).
"""

import json
import os
import sys
import time
from pathlib import Path

from babelith.infrastructure.proc import ProcessTree

REPO = Path(__file__).resolve().parents[3]
FAKE = REPO / "runtimes" / "fake" / "fake_engine.py"

work = Path(sys.argv[1])
tree = ProcessTree.spawn([sys.executable, str(FAKE)], dict(os.environ), work, work / "err.log")
assert tree.popen.stdin is not None and tree.popen.stdout is not None
load = {"protocol_version": 1, "request_id": "l", "type": "load",
        "payload": {"heartbeat_s": 30, "behavior": {"spawn_grandchild": True}}}  # fmt: skip
tree.popen.stdin.write((json.dumps(load) + "\n").encode())
tree.popen.stdin.flush()
while True:
    m = json.loads(tree.popen.stdout.readline())
    if m["type"] == "ready":
        break
print(json.dumps({"engine_pid": tree.pid, "grandchild_pid": m["payload"]["grandchild_pid"]}))
sys.stdout.flush()
time.sleep(600)
