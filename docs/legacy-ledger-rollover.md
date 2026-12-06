# Legacy ledger rollover

If a plan exceeds the Unix ledger scan budget of 32 files or 8 MiB, stop its workers and initialize a fresh named plan for the remaining work. Keep the old plan and its ledgers as the history. Before the new workers start, run the following once with the two plan directory paths. It scans the old history offline one row at a time and creates a small carry-forward record at the highest recorded tick. The next append starts at that tick plus one. The new plan has its own completion gate.

```sh
python3 -I - /path/to/old/plan /path/to/new/plan <<'PY'
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

old, new = map(Path, sys.argv[1:])
if not old.is_dir() or not new.is_dir() or old.samefile(new):
    sys.exit("Supply two different, existing plan directories.")
if any(new.glob("ledger-*.jsonl")):
    sys.exit("The destination must have no ledger entries yet.")
highest = 0
for path in old.glob("ledger-*.jsonl"):
    if path.is_symlink() or not path.is_file():
        sys.exit(f"Expected a regular ledger file: {path}")
    with path.open("rb") as source:
        for line in source:
            row = json.loads(line)
            tick = row["tick"]
            if type(tick) is not int or not 0 < tick < 2**63 - 1:
                sys.exit(f"Invalid tick in {path}")
            highest = max(highest, tick)
if not 0 < highest < 2**63 - 2:
    sys.exit("History is empty or has exhausted the tick range.")
row = dict(tick=highest, ts=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           event="note", agent="rollover", phase="", files=[],
           summary="Continued from the archived plan")
os.umask(0o077)
with (new / "ledger-rollover.jsonl").open("x", encoding="utf-8") as target:
    target.write(json.dumps(row) + "\n")
    target.flush()
    os.fsync(target.fileno())
PY
```
