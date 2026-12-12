"""Pi event adapter for the shared memory reminder policy."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ledgerlib.nudge import NudgeEvent, evaluate


def main():
    payload = json.load(sys.stdin)
    event = NudgeEvent.from_payload(payload, host="pi")
    if event is None:
        raise ValueError("Invalid Pi memory event")
    result = evaluate(event)
    if result.visible_status:
        print(json.dumps({"kind": "add_context", "content": f"memory-ledger: {result.status}"}))
    elif result.status == "nudged":
        print(json.dumps({"kind": "add_context", "content": result.message}))


if __name__ == "__main__":
    main()
