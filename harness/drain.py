"""Drains the manager before a deploy (the user's choice, 2026-12-26): it starts nothing new, holds
schedules that come due, and this waits for its live runs to finish. Run inside the manager's
container (deploy/deploy.sh does):

    python -m harness.drain --wait 1800    drain, and wait up to 30 minutes for live runs to end
    python -m harness.drain --off          start runs again (a deploy that didn't go ahead)

Exits 0 once nothing's live. If runs are still live when the time's up, it says which, turns draining
off again so the harness carries on, and exits 1, so the deploy stops rather than cut them off.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import httpx


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m harness.drain")
    parser.add_argument("--wait", type=int, default=1800, help="seconds to wait for live runs to end")
    parser.add_argument("--off", action="store_true", help="stop draining")
    args = parser.parse_args()
    base = f"http://{os.environ.get('HARNESS_LISTEN', '127.0.0.1')}:8100/api/drain"
    headers = {"authorization": f"Bearer {os.environ['HARNESS_MANAGER_TOKEN']}"}
    with httpx.Client(timeout=30, headers=headers) as http:
        if args.off:
            http.post(base, json={"on": False}).raise_for_status()
            print("Not draining: runs start again.")
            return
        state = http.post(base, json={"on": True}).json()
        until = time.monotonic() + args.wait
        said = None
        while state["live"]:
            if time.monotonic() >= until:
                http.post(base, json={"on": False}).raise_for_status()
                runs = ", ".join(f"{r['set']}/{r['agent']} ({r['id']}, {r['status']})" for r in state["live"])
                print(f"Still running after {args.wait} seconds: {runs}. Not draining any more; the deploy should wait, or go ahead with --force (they'd be started again after it).")
                sys.exit(1)
            if said != len(state["live"]):
                said = len(state["live"])
                print(f"Draining: waiting for {said} live run{'s' if said != 1 else ''} to finish.", flush=True)
            time.sleep(5)
            state = http.get(base).json()
        held = f", {state['held']} held for after the deploy" if state["held"] else ""
        print(f"Drained: nothing's running{held}.")


if __name__ == "__main__":
    main()
